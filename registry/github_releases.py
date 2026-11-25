"""
Varre os Releases do GitHub do repo `pdv-local` e atualiza o catalogo mestre
de versoes do SyncAgent/PDV (VersaoAgente).

Alternativa ao push vindo do CI (registry/release_api.py): em vez de alguem
(ou o workflow de release) ter que avisar o CP toda vez que uma versao nova
sai, o CP mesmo verifica sob demanda -- botao "Verificar novas versoes" na
tela Clientes > Versoes do Agente -- e periodicamente pela task agendada
`registry.tasks.task_verificar_versoes_agente_github` (migration 0037).

So popula o CATALOGO (global) -- nao permite a versao pra nenhum cliente
sozinho, mesmo comportamento do release_api.py.
"""

import requests
from django.conf import settings

from .models import VersaoAgente
from .release_api import EnvioNaoEnfileirado, upsert_versao_agente
from .versoes import _tupla, eh_semver, maior

GITHUB_API_BASE = "https://api.github.com"


def _repo():
    return getattr(settings, "PDV_LOCAL_GITHUB_REPO", "EmporioAutomacao/pdv-local")


def fetch_github_releases(per_page=30):
    url = f"{GITHUB_API_BASE}/repos/{_repo()}/releases"
    headers = {"Accept": "application/vnd.github+json"}
    token = (getattr(settings, "GITHUB_TOKEN", "") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    response = requests.get(url, params={"per_page": per_page}, headers=headers, timeout=20)
    response.raise_for_status()
    return response.json()


def _versao_da_tag(release):
    """'v1.6.58' -> '1.6.58'. Fonte unica da conversao (o loop e o calculo do piso usam a mesma)."""
    tag = (release.get("tag_name") or "").strip()
    return tag[1:] if tag.startswith("v") else tag


def _find_asset(assets, nome, sufixo):
    """Pelo nome exato (`pdv-local-vX.Y.Z.zip`); sem ele, o unico asset com o sufixo (release antigo com
    outro nome). Com mais de um candidato, nenhum: um release com outro .zip nao pode emprestar a URL.
    Asset com upload ainda em andamento (`state` != "uploaded") conta como ausente: a verificacao agendada
    pode rodar no meio do upload do CI e o release e tentado de novo na rodada seguinte."""
    def pronto(asset):
        return asset.get("state", "uploaded") == "uploaded"

    exatos = [a for a in assets if a.get("name", "") == nome]
    if exatos:
        # O pacote certo existe: ele ou nada (ainda subindo = tenta na proxima rodada), nunca outro .zip.
        return exatos[0] if pronto(exatos[0]) else None
    candidatos = [a for a in assets if a.get("name", "").endswith(sufixo)]
    return candidatos[0] if len(candidatos) == 1 and pronto(candidatos[0]) else None


def _fetch_sha256_content(asset):
    response = requests.get(asset["browser_download_url"], timeout=20)
    response.raise_for_status()
    # Conteudo tipico do arquivo .sha256: "HASH  nome-do-arquivo.zip"
    primeira_palavra = response.text.strip().split()
    if not primeira_palavra:
        raise ValueError("arquivo .sha256 vazio")
    return primeira_palavra[0].upper()


def sync_versoes_from_github(per_page=30, so_novas=False):
    """Varre os releases do GitHub e faz upsert de VersaoAgente pra cada um
    que tiver um pacote `pdv-local-vX.Y.Z.zip` + `.zip.sha256` publicados.
    Ignora rascunhos e pre-releases. Nunca apaga nada do catalogo -- so
    cria/atualiza. `erp_minimo` de uma versao ja cadastrada nunca e mexido
    aqui (o GitHub nao tem essa informacao; fica so no controle manual do
    admin).

    `so_novas=True` (rodada agendada): so cadastra release com versao MAIOR
    que a maior do catalogo (contando as aposentadas). Sem nada no catalogo,
    so o release mais recente. Assim um release antigo nunca
    cadastrado nao entra sozinho como ativo para os clientes automaticos
    (versao nao e excluida do catalogo -- o admin bloqueia; aposenta-se com
    ativo=False). Os demais releases sao pulados sem tocar nem baixar nada;
    tag fora do padrao vX.Y.Z do release mais novo vai para `ignoradas`. Sem isso cada rodada baixaria o
    .sha256 e faria `update_or_create` em todas as versoes, disparando o
    signal `versao_agente_atualizada`, que reenfileira a sincronizacao de
    versoes de todos os clientes automaticos (e dos que curam cada versao).
    O botao manual continua com a varredura completa (corrige SHA256/notas)."""
    releases = fetch_github_releases(per_page=per_page)
    # versao -> (download_url, sha256, release_notes) do que ja esta no catalogo.
    cadastradas = {
        versao: (url, sha, notas)
        for versao, url, sha, notas in VersaoAgente.objects.values_list(
            "versao", "download_url", "sha256", "release_notes",
        )
    }
    publicadas = {
        _versao_da_tag(r) for r in releases if not r.get("draft") and not r.get("prerelease")
    }
    # Piso: a maior versao do catalogo, contando as aposentadas. Nada abaixo dele entra sozinho, mesmo que
    # um release mais novo seja apagado ou reetiquetado no GitHub. Numero digitado errado acima de tudo
    # (1.60.0 no lugar de 1.6.0) trava a descoberta ate ser corrigido no campo Versao do admin.
    piso = maior(*cadastradas) if so_novas else ""
    # Sem piso (catalogo vazio): so o mais recente, nunca uma carga dos ultimos 30 releases.
    mais_recente = maior(*publicadas) if so_novas and not piso else ""
    # So o release mais novo avisa de tag fora do padrao (um antigo avisaria a cada rodada, para sempre).
    primeiro_publicado = next(
        (_versao_da_tag(r) for r in releases if not r.get("draft") and not r.get("prerelease")), "",
    )

    criadas = []
    atualizadas = []
    ignoradas = []
    envio_falhou = []

    for release in releases:
        if release.get("draft") or release.get("prerelease"):
            continue

        versao = _versao_da_tag(release)
        if not versao:
            continue
        if so_novas:
            if not eh_semver(versao):
                if versao == primeiro_publicado and versao not in cadastradas:
                    ignoradas.append((versao, "tag fora do padrao vX.Y.Z; cadastre pelo botao ou corrija a tag"))
                continue
            if piso and _tupla(versao) <= _tupla(piso):
                continue
            if not piso and versao != mais_recente:
                continue

        assets = release.get("assets", [])
        zip_asset = _find_asset(assets, f"pdv-local-v{versao}.zip", ".zip")
        sha_asset = _find_asset(assets, f"pdv-local-v{versao}.zip.sha256", ".zip.sha256")

        if not zip_asset or not sha_asset:
            ignoradas.append((
                versao,
                "pacote .zip ou .zip.sha256 ausente ou ainda subindo; a rodada seguinte tenta de novo, mas se"
                " um release maior for cadastrado antes este fica de fora: cadastre pelo botao Verificar novas"
                " versoes",
            ))
            continue

        try:
            sha256 = _fetch_sha256_content(sha_asset)
        except Exception as exc:
            ignoradas.append((versao, f"falha ao ler o .sha256: {exc}"))
            continue

        download_url = zip_asset["browser_download_url"]
        release_notes = (release.get("body") or "")[:2000]
        # Sem mudanca nao regrava: cada save dispara `versao_agente_atualizada` (envio para os clientes
        # automaticos e para quem cura a versao) e a tela listava todas como "atualizadas".
        # Notas comparadas nos mesmos 2000 caracteres: o CI (release_api) grava sem cortar.
        atual = cadastradas.get(versao)
        if atual and (atual[0], atual[1], (atual[2] or "")[:2000]) == (download_url, sha256, release_notes):
            continue

        # A rodada agendada so cria: se o CI cadastrou a versao no meio da varredura, nao sobrescreve as
        # notas completas dele com o corte de 2000 caracteres nem dispara um segundo envio.
        if so_novas and VersaoAgente.objects.filter(versao=versao).exists():
            continue

        try:
            _, created = upsert_versao_agente(
                versao=versao,
                download_url=download_url,
                sha256=sha256,
                release_notes=release_notes,
                # erp_minimo intencionalmente omitido (None) -- upsert_versao_agente
                # preserva o valor ja cadastrado manualmente, se houver.
            )
        except EnvioNaoEnfileirado as exc:
            (atualizadas if versao in cadastradas else criadas).append(versao)
            envio_falhou.append((versao, str(exc.causa)))
            continue
        except Exception as exc:
            # Validacao (sha256 invalido, url vazia) recusa antes de gravar: nada mudou.
            ignoradas.append((versao, str(exc)))
            continue

        (criadas if created else atualizadas).append(versao)

    return {
        "criadas": criadas, "atualizadas": atualizadas, "ignoradas": ignoradas, "envio_falhou": envio_falhou,
    }
