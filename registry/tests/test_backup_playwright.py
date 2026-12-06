import io
import os
import re
from datetime import timedelta
import tarfile
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test.utils import override_settings
from django.utils import timezone
from django.urls import reverse

from registry.models import BackupCliente, Cliente, Plano
from registry.tests.helpers_storage import instalar_fake_bucket
from registry.tests.playwright_base import PlaywrightAdminTestCase


def _fake_run_sem_containers(cmd, *args, **kwargs):
    if cmd[:2] == ['docker', 'ps']:
        return SimpleNamespace(stdout='', stderr='', returncode=0)
    if cmd[:3] == ['docker', 'volume', 'inspect']:
        # nenhum volume do cliente neste nó
        return SimpleNamespace(stdout=b'', stderr=b'', returncode=1)
    if cmd[:3] == ['docker', 'service', 'ps']:
        # sem Swarm: a descoberta do nó falha e o backup cai na fila padrão
        return SimpleNamespace(stdout='', stderr='', returncode=1)
    raise AssertionError(f'comando docker inesperado no teste (sem containers do cliente): {cmd}')


def _make_tar_bytes(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@override_settings(CELERY_TASK_ALWAYS_EAGER=True, CELERY_TASK_EAGER_PROPAGATES=True)
class BackupClientePlaywrightTests(PlaywrightAdminTestCase):
    def setUp(self):
        # O subprocess falso destes testes só conhece os comandos do backup.
        p = patch('registry.versoes.tag_em_execucao', return_value='')
        p.start()
        self.addCleanup(p.stop)
        self.user = get_user_model().objects.create_superuser(
            username='admin_backup_pw',
            email='admin-backup-pw@example.com',
            password='SenhaSegura123!',
        )
        self.plano = Plano.objects.create(slug='basico-pw', nome='Basico PW', preco_mensal='0.00')
        # status='ativo' evita que o signal post_save dispare task_provisionar_cliente
        # (que so roda para clientes criados com status='aguardando_provisao').
        self.cliente = Cliente.objects.create(
            slug='pw-backup-teste',
            nome='Cliente Playwright Backup',
            cnpj='11.222.333/0001-55',
            email_contato='cliente-pw@example.com',
            subdominio='pw-backup-teste.ararasuite.com.br',
            plano=self.plano,
            status='ativo',
        )

        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.cp_backup_dir = os.path.join(self.tmpdir.name, 'backups')
        self.clientes_base_path = os.path.join(self.tmpdir.name, 'clientes')

        self.env_patch = patch.dict(os.environ, {
            'CP_BACKUP_DIR': self.cp_backup_dir,
            'CLIENTES_BASE_PATH': self.clientes_base_path,
        })
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

        # o backup grava no bucket (configurado em Admin > Configurações); aqui, um bucket falso
        self.bucket = instalar_fake_bucket(self)

    def _url_change(self):
        return f'{self.live_server_url}{reverse("admin:registry_cliente_change", args=[self.cliente.pk])}'

    def _abrir_aba(self, nome, alvo=None):
        # a página do Cliente é dividida em abas (Unfold); os <a> do menu de abas não têm href.
        # abas_cliente.js restaura a última aba lembrada logo depois do load e desfaz um clique cedo
        # demais: com `alvo`, repete o clique até ele ficar visível.
        aba = self.page.locator('nav a', has_text=nome).first
        if alvo is None:
            aba.click()
            return
        for _ in range(10):
            aba.click()
            try:
                alvo.wait_for(state='visible', timeout=1500)
                return
            except Exception:
                continue
        alvo.wait_for(state='visible')

    def _disparar_backup(self):
        url_change = self._url_change()
        self.page.goto(url_change)
        self._abrir_aba('Backups')
        self.page.once('dialog', lambda dialog: dialog.accept())
        self.page.get_by_role('link', name='Novo Backup').click()
        # o redirect leva ao console ao vivo: ?acompanhar=<id>
        self.page.wait_for_url(re.compile(r'/change/\?acompanhar=\d+'))

    def test_backup_sem_containers_do_cliente_mostra_badge_de_erro_com_motivo(self):
        self.autenticar_admin(self.user)

        with patch('subprocess.run', side_effect=_fake_run_sem_containers):
            self._disparar_backup()

        # o console ao vivo abre sozinho na aba Backups e mostra as etapas executadas
        console = self.page.locator('#bk-console')
        console.wait_for()
        self.page.wait_for_function("document.getElementById('bk-log').textContent.includes('CONCLU') || document.getElementById('bk-log').textContent.includes('ERRO')")
        log = self.page.locator('#bk-log').inner_text()
        self.assertIn('Backup solicitado', log)
        self.assertIn('Worker', log)
        self.assertIn('[1/5] Banco de dados', log)
        self.assertIn('AVISO: container pw-backup-teste_db não encontrado', log)
        self.assertIn('ERRO: nenhum conteúdo foi capturado', log)
        self.assertIn('Erro', self.page.locator('#bk-estado').inner_text())
        self.assertTrue(self.page.locator('#bk-atualizar').is_visible())

        linha_backup = self.page.locator('tr', has_text='pw-backup-teste_db')
        linha_backup.wait_for()
        texto = linha_backup.inner_text()

        self.assertIn('Erro', texto)
        self.assertIn('pw-backup-teste_db', texto)
        # Nenhum link de download deve aparecer para um backup vazio/com erro.
        self.assertEqual(linha_backup.get_by_text('Baixar').count(), 0)

        # A UI trunca a mensagem em 100 caracteres; o motivo completo (todas as
        # etapas puladas) fica registrado por inteiro no banco.
        backup = BackupCliente.objects.get(cliente=self.cliente)
        self.assertEqual(backup.status, 'erro')
        self.assertIn('pw-backup-teste_db', backup.mensagem)
        self.assertIn('pw-backup-teste_media', backup.mensagem)
        self.assertIn('Diretorio de configuracao', backup.mensagem)
        self.assertEqual(backup.tamanho_bytes, 0)
        self.assertEqual(backup.arquivo_path, '')

    def test_backup_com_config_mas_sem_containers_mostra_badge_concluido_com_aviso(self):
        self.autenticar_admin(self.user)

        cliente_dir = os.path.join(self.clientes_base_path, self.cliente.slug)
        os.makedirs(cliente_dir)
        with open(os.path.join(cliente_dir, '.env'), 'w', encoding='utf-8') as f:
            f.write('FOO=bar\n')

        with patch('subprocess.run', side_effect=_fake_run_sem_containers):
            self._disparar_backup()

        linha_backup = self.page.locator('tr', has_text='pw-backup-teste_db')
        linha_backup.wait_for()
        texto = linha_backup.inner_text()

        self.assertIn('Concluído', texto)
        self.assertIn('pw-backup-teste_db', texto)
        self.assertEqual(linha_backup.get_by_text('Baixar').count(), 1)

        backup = BackupCliente.objects.get(cliente=self.cliente)
        self.assertEqual(backup.status, 'concluido')
        self.assertGreater(backup.tamanho_bytes, 0)
        self.assertIn('pw-backup-teste_db', backup.mensagem)
        self.assertIn('pw-backup-teste_media', backup.mensagem)

    def test_importar_backup_manual_mostra_tag_manual_na_lista(self):
        self.autenticar_admin(self.user)
        url_change = f'{self.live_server_url}{reverse("admin:registry_cliente_change", args=[self.cliente.pk])}'
        tar_bytes = _make_tar_bytes({'db.sql': b'-- dump', 'media/foo.txt': b'conteudo'})

        self.page.goto(url_change)
        self._abrir_aba('Backups')
        self.page.get_by_role('link', name='Importar Backup').click()
        self.page.locator('input[type="file"][name="arquivo"]').set_input_files({
            'name': 'meu_backup.tar.gz',
            'mimeType': 'application/gzip',
            'buffer': tar_bytes,
        })
        self.page.get_by_role('button', name='Enviar backup').click()
        self.page.wait_for_url(url_change)
        self._abrir_aba('Backups')

        linha_backup = self.page.locator('tr', has_text='manual')
        linha_backup.wait_for()
        texto = linha_backup.inner_text()
        self.assertIn('Concluído', texto)
        self.assertEqual(linha_backup.get_by_text('Baixar').count(), 1)

        backup = BackupCliente.objects.get(cliente=self.cliente)
        self.assertEqual(backup.origem, 'manual')
        self.assertEqual(backup.status, 'concluido')
        self.assertEqual(backup.mensagem, '')

    def test_pagina_do_cliente_e_dividida_em_abas(self):
        self.autenticar_admin(self.user)
        self.page.goto(self._url_change())
        nav = self.page.locator('nav a')
        nav.first.wait_for()
        rotulos = [t.strip() for t in nav.all_inner_texts()]
        for esperado in ('Cadastro', 'Acesso e Infraestrutura', 'Plano e Faturamento', 'Versões', 'Status e Ações', 'Backups'):
            self.assertIn(esperado, rotulos)
        # trocar de aba mostra o conteúdo daquela aba e esconde o da anterior
        def campo(texto):
            return self.page.locator('label', has_text=texto).first

        campo('Cnpj').wait_for(state='visible')  # aba inicial: Cadastro
        self._abrir_aba('Acesso e Infraestrutura', alvo=campo('Subdominio'))
        campo('Cnpj').wait_for(state='hidden')
        self._abrir_aba('Cadastro', alvo=campo('Cnpj'))
        campo('Subdominio').wait_for(state='hidden')

    def test_operacao_parada_mostra_alerta_e_interromper_encerra(self):
        self.autenticar_admin(self.user)
        backup = BackupCliente.objects.create(cliente=self.cliente)  # em_andamento
        BackupCliente.objects.filter(pk=backup.pk).update(
            log='[10:00:00] Backup solicitado.\n[10:00:01] Tarefa enviada à fila "no.worker-9". Aguardando um worker do nó iniciar…\n',
            atividade_em=timezone.now() - timedelta(seconds=200),
            criado_em=timezone.now() - timedelta(seconds=210),
        )
        self.page.goto(self._url_change())  # operação em andamento: o console abre sozinho na aba Backups
        estado = self.page.locator('#bk-estado')
        estado.wait_for()
        self.page.wait_for_function("document.getElementById('bk-estado').textContent.includes('travado')")
        self.assertIn('Sem atividade', estado.inner_text())
        self.assertIn('Aguardando um worker', self.page.locator('#bk-log').inner_text())
        self.assertIn('agente-no', self.page.locator('#bk-aviso').inner_text())

        botao = self.page.locator('#bk-int')
        self.assertTrue(botao.is_visible())
        self.page.once('dialog', lambda dialog: dialog.accept())
        botao.click()
        self.page.wait_for_function("document.getElementById('bk-estado').textContent.includes('Erro')")
        # a lista se atualiza sozinha (sem recarregar a página): a linha deixa de ser "Em andamento"
        self.page.wait_for_function("!document.getElementById('bk-tabela').textContent.includes('Em andamento')")
        self.assertIn('Erro', self.page.locator('#bk-tabela tr').nth(1).inner_text())
        self.assertIn('Interrompida manualmente', self.page.locator('#bk-log').inner_text())

        backup.refresh_from_db()
        self.assertEqual(backup.status, 'erro')
        self.assertIn('Interrompida manualmente', backup.mensagem)
        self.assertIn('Interrompida manualmente', backup.log)
