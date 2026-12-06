import uuid
from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models

sha256_hex_validator = RegexValidator(
    regex=r"^[0-9A-Fa-f]{64}$",
    message="Deve ser o hash SHA256 em hexadecimal (64 caracteres) — o conteudo do arquivo "
    ".sha256, nao a URL dele.",
)


class Modulo(models.Model):
    slug = models.SlugField(primary_key=True)
    nome = models.CharField(max_length=100)
    descricao = models.TextField(blank=True)
    preco_mensal = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    ativo = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'Módulo'
        verbose_name_plural = 'Módulos'
        ordering = ['nome']

    def __str__(self):
        return self.nome


class Plano(models.Model):
    slug = models.SlugField(primary_key=True)
    nome = models.CharField(max_length=100)
    descricao = models.TextField(blank=True)
    preco_mensal = models.DecimalField(max_digits=8, decimal_places=2)
    max_usuarios = models.PositiveIntegerField(default=0, help_text='0 = ilimitado')
    max_empresas = models.PositiveIntegerField(default=1)
    recursos_cpu = models.PositiveIntegerField(default=1)
    recursos_ram_gb = models.PositiveIntegerField(default=2)
    modulos_inclusos = models.ManyToManyField(Modulo, blank=True)
    ativo = models.BooleanField(default=True)
    destaque = models.BooleanField(default=False)
    ordem = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = 'Plano'
        verbose_name_plural = 'Planos'
        ordering = ['ordem']

    def __str__(self):
        return self.nome


regiao_slug_validator = RegexValidator(
    regex=r"^[a-z0-9][a-z0-9-]*$",
    message="Use só letras minúsculas sem acento, números e hífen (ex.: hostinger, sao-paulo).",
)


class Regiao(models.Model):
    """Região de placement no Swarm: o slug é o valor do label ``region`` do nó."""

    slug = models.CharField(
        'Código', max_length=20, primary_key=True, validators=[regiao_slug_validator],
        help_text='Valor do label do nó no Swarm (node.labels.region). Não pode ser alterado depois de salvo.',
    )
    nome = models.CharField(max_length=100, unique=True)
    ativo = models.BooleanField(default=True, help_text='Regiões inativas não aparecem no cadastro de hosts.')
    observacoes = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Região'
        verbose_name_plural = 'Regiões'
        ordering = ['slug']

    def __str__(self):
        return self.nome


class HostInfraestrutura(models.Model):
    TIPO_CHOICES = [('vps', 'VPS'), ('dedicado', 'Dedicado'), ('cloud_vm', 'Cloud VM')]

    nome = models.CharField(max_length=100, unique=True)
    swarm_node_id = models.CharField(max_length=100, blank=True)
    ip = models.GenericIPAddressField()
    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES, default='dedicado')
    regiao = models.ForeignKey(
        Regiao, on_delete=models.PROTECT, db_column='regiao', related_name='hosts',
        verbose_name='Região',
    )
    ativo = models.BooleanField(default=True)
    recebe_novos_clientes = models.BooleanField(
        'Recebe clientes novos', default=False,
        help_text='Clientes novos (cadastro do site e sugestão no admin) vão para o host marcado com menos '
                  'clientes. Sem nenhum marcado, vale o primeiro host ativo (região e nome em ordem alfabética).',
    )
    observacoes = models.TextField(blank=True)

    # Sinalizador de saúde (registry/hosts.py): Swarm (manager) + resposta do worker do CP no nó.
    # CPUs/memória (Swarm) e disco (worker) também vêm dessa verificação — não são digitados.
    STATUS_CHOICES = [
        ('online', 'Online'),
        ('atencao', 'Atenção'),
        ('offline', 'Offline'),
        ('nao_verificado', 'Não verificado'),
    ]
    status_conexao = models.CharField('Status', max_length=20, choices=STATUS_CHOICES, default='nao_verificado')
    status_mensagem = models.TextField('Detalhe do status', blank=True)
    verificado_em = models.DateTimeField('verificado em', null=True, blank=True)
    no_hostname = models.CharField('hostname do nó', max_length=100, blank=True)
    agente_respondeu_em = models.DateTimeField('worker do CP respondeu em', null=True, blank=True)
    disco_livre_bytes = models.BigIntegerField(null=True, blank=True)
    disco_total_bytes = models.BigIntegerField('Disco', null=True, blank=True)
    cpus_swarm = models.FloatField('CPUs', null=True, blank=True)
    ram_bytes_swarm = models.BigIntegerField('Memória', null=True, blank=True)
    containers_clientes = models.PositiveIntegerField('containers de clientes', null=True, blank=True)

    class Meta:
        verbose_name = 'Host de Infraestrutura'
        verbose_name_plural = 'Hosts de Infraestrutura'
        ordering = ['regiao', 'nome']

    def __str__(self):
        return f'{self.nome} ({self.regiao_id})'


class Cliente(models.Model):
    STATUS_CHOICES = [
        ('aguardando_provisao', 'Aguardando Provisionamento'),
        ('provisionando', 'Provisionando'),
        ('ativo', 'Ativo'),
        ('trial', 'Trial'),
        ('trial_expirado', 'Trial Expirado'),
        ('suspenso', 'Suspenso'),
        ('cancelado', 'Cancelado'),
        ('erro_provisao', 'Erro no Provisionamento'),
        ('atualizando', 'Atualizando'),
    ]
    # Passar de um grupo para o outro no admin para ou religa web e cron (registry/signals.py).
    # Os demais status são de provisionamento e não mexem em réplicas.
    STATUS_NO_AR = ('ativo', 'trial', 'atualizando')
    STATUS_FORA_DO_AR = ('suspenso', 'cancelado', 'trial_expirado')

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(unique=True)
    nome = models.CharField(max_length=200)
    cnpj = models.CharField(max_length=18, unique=True)
    email_contato = models.EmailField()
    telefone = models.CharField(max_length=20, blank=True)

    host = models.ForeignKey(HostInfraestrutura, null=True, blank=True, on_delete=models.SET_NULL)
    versao_erp = models.CharField(
        max_length=20, blank=True,
        verbose_name='Versão ERP (alvo)',
        help_text='Tag da imagem Docker pedida no provisionamento/atualização. '
        'Não é necessariamente a versão em execução — veja "Versão Atual".',
    )
    versao_erp_detectada = models.CharField(
        max_length=20, blank=True,
        verbose_name='Versão ERP em execução',
        help_text='Lida de GET /health/ (ou /v1/cp/status) da instância. Atualizada '
        'pela verificação de saúde e pela coleta de versões.',
    )
    versao_erp_maxima = models.CharField(
        max_length=20, blank=True, editable=False,
        verbose_name='Maior versão ERP já vista',
        help_text='Piso da trava anti-downgrade (registry/versoes.py). Só sobe.',
    )
    versoes_detectadas_em = models.DateTimeField(
        null=True, blank=True, verbose_name='Versões verificadas em',
    )
    deteccao_versoes_erro = models.CharField(
        max_length=300, blank=True,
        verbose_name='Erro na última coleta de versões',
    )
    # Espaço dos volumes do stack (pgdata + media + backups) no nó do host, medido pelo ping do host
    # (registry/hosts.py::registrar_disco_clientes, no máximo a cada 30 min). Não inclui os backups no bucket.
    disco_bytes = models.BigIntegerField('Disco', null=True, blank=True, editable=False)
    disco_detalhe = models.JSONField(default=dict, blank=True, editable=False)
    disco_medido_em = models.DateTimeField('Disco medido em', null=True, blank=True, editable=False)
    stack_path = models.CharField(max_length=500, blank=True)
    subdominio = models.CharField(max_length=100, unique=True)
    dominios_aplicados = models.JSONField(
        default=list, blank=True, editable=False,
        help_text='Hostnames publicados no Cloudflare (DNS + ingress do tunnel) no último '
        '"Aplicar Configurações". É por ele que o CP sabe o que remover quando um domínio sai da lista.',
    )

    TEMA_CHOICES = [
        ('dedetizadora', 'Dedetizadora (verde)'),
        ('dedetizadora2', 'Dedetizadora 2 (azul + animações)'),
        ('loja', 'Loja (claro premium)'),
    ]

    plano = models.ForeignKey(Plano, on_delete=models.PROTECT)
    modulos_ativos = models.ManyToManyField(Modulo, blank=True)
    tema_site = models.CharField(
        max_length=50,
        choices=TEMA_CHOICES,
        default='loja',
        verbose_name='Tema do site',
        help_text='Template visual da landing page pública do cliente.',
    )

    asaas_customer_id = models.CharField(max_length=100, blank=True)
    asaas_subscription_id = models.CharField(max_length=100, blank=True)
    isento_cobranca = models.BooleanField(
        default=False,
        verbose_name='Isento de cobrança',
        help_text='Marque para clientes de teste ou parceiros — nenhuma cobrança será gerada.',
    )
    motivo_isencao = models.CharField(
        max_length=200, blank=True,
        verbose_name='Motivo da isenção',
    )

    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='aguardando_provisao', db_index=True)

    atualizacao_automatica_agente = models.BooleanField(
        default=False,
        verbose_name='Atualização automática (sempre a última versão)',
        help_text='Quando ligado, ignora a curadoria manual abaixo e envia todo o catálogo de '
        'versões ATIVAS para o ERP deste cliente. A tela "Atualizar App" do Tray passa a oferecer '
        'sempre a versão mais nova compatível — sem a equipe precisar adicionar cada release aqui. '
        'As travas de downgrade e de versão mínima de ERP continuam valendo (lado erp/SyncAgent). '
        'A lista "Versões permitidas" fica guardada e volta a valer se desligar.',
    )
    versoes_permitidas = models.ManyToManyField(
        'VersaoAgente', blank=True, related_name='clientes',
        verbose_name='Versões do SyncAgent/PDV permitidas',
        help_text='Conjunto que este cliente pode escolher para atualizar (curadoria da equipe). '
        'O dono da loja escolhe dentro deste conjunto na tela "Atualizar App" do Tray; nunca '
        'consegue fazer downgrade, mesmo que uma versão menor esteja marcada aqui (trava do '
        'lado erp/SyncAgent). Versões que exigem um ERP mais novo que "Versão ERP" abaixo '
        'chegam desabilitadas no Tray, com o motivo.',
    )
    integracao_secret = models.CharField(
        max_length=100, blank=True,
        verbose_name='Segredo de integração CP → ERP',
        help_text='Gerado no provisionamento. Usado como Bearer token nas chamadas HTTPS do CP '
        'para esta instância (ex.: sincronizar versões permitidas). Rotacione se suspeitar de '
        'vazamento — reprovisionar/reaplicar módulos gera um novo.',
    )

    trial_ate = models.DateField(null=True, blank=True)
    data_ativacao = models.DateField(null=True, blank=True)
    data_suspensao = models.DateField(null=True, blank=True)
    data_cancelamento = models.DateField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)
    observacoes = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Cliente'
        verbose_name_plural = 'Clientes'
        ordering = ['-criado_em']
        db_table = 'registry_cliente'
        permissions = [
            ('destruir_cliente', 'Pode destruir cliente (backup final arquivado por 90 dias)'),
        ]

    def __str__(self):
        return f'{self.nome} ({self.slug})'

    @property
    def host_publico(self):
        """Domínio principal (DominioCliente.principal) ou, sem ele, o subdomínio."""
        from .dominios import host_publico
        return host_publico(self)

    @property
    def url(self):
        return f'https://{self.host_publico}'


class DominioCliente(models.Model):
    """Domínio próprio de um cliente, além do subdomínio. Publicado pelo "Aplicar Configurações".

    Regras em `registry/dominios.py` e docs/registry/dominios-multiplos.md.
    """
    MODO_CHOICES = [
        ('servir', 'Abre o ERP'),
        ('redirecionar', 'Redireciona (301) para o principal'),
    ]

    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name='dominios')
    dominio = models.CharField(
        max_length=253, unique=True, verbose_name='Domínio',
        help_text='Ex.: loja.com.br ou erp.loja.com.br (sem https:// nem caminho).',
    )
    modo = models.CharField(
        max_length=20, choices=MODO_CHOICES, default='servir', verbose_name='Modo',
        help_text=('Redireciona: o Traefik responde 301/308 para o principal. Não use em domínio onde um SyncAgent/PDV foi ativado: o redirect descarta o token e a sincronização para (401).'),
    )
    principal = models.BooleanField(
        default=False, verbose_name='Principal',
        help_text='Endereço de acesso do cliente (link, e-mail, health check). No máximo um; '
        'sem nenhum marcado, vale o subdomínio.',
    )
    incluir_www = models.BooleanField(
        default=True, verbose_name='Incluir www',
        help_text='Publica também www.<domínio>, redirecionando (301). Desligue em subdomínios '
        '(erp.loja.com.br) se não quiser www.erp.loja.com.br.',
    )
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Domínio'
        verbose_name_plural = 'Domínios'
        ordering = ['-principal', 'dominio']
        db_table = 'registry_dominiocliente'
        constraints = [
            models.UniqueConstraint(
                fields=['cliente'], condition=models.Q(principal=True),
                name='dominio_principal_unico_por_cliente',
            ),
        ]

    def __str__(self):
        return self.dominio

    def clean(self):
        from django.core.exceptions import ValidationError
        from . import dominios

        self.dominio = dominios.normalizar(self.dominio)
        erros = {}
        if not dominios.formato_valido(self.dominio):
            erros['dominio'] = 'Informe só o domínio (ex.: loja.com.br), sem https://, caminho ou porta.'
        elif dominios.da_plataforma(self.dominio):
            erros['dominio'] = 'Domínios da AraraSuite não entram aqui: o subdomínio do cliente já é publicado.'
        else:
            meus = dominios.hostnames_do_dominio(self)
            if Cliente.objects.filter(subdominio__in=meus).exists():
                erros['dominio'] = 'Este domínio já é o subdomínio de um cliente.'
            else:
                outros = DominioCliente.objects.exclude(pk=self.pk)
                if self.cliente_id:
                    outros = outros.exclude(cliente_id=self.cliente_id)
                ocupados = {n for d in outros for n in dominios.hostnames_do_dominio(d)}
                conflito = next((n for n in meus if n in ocupados), None)
                if conflito:
                    erros['dominio'] = f'{conflito} já está em uso por outro cliente.'
        if self.principal and self.modo != 'servir':
            erros['principal'] = 'O domínio principal precisa abrir o ERP (modo "Abre o ERP").'
        if self.incluir_www and self.dominio.startswith('www.'):
            self.incluir_www = False
        if erros:
            raise ValidationError(erros)

    def get_constraints(self):
        # Só para a validação do full_clean: o "um principal por cliente" é conferido entre as
        # linhas enviadas (admin._DominiosFormSet), que também desmarca o principal antigo antes de
        # gravar. Validar contra o banco aqui impediria trocar o principal num único salvamento.
        # A constraint do banco continua valendo.
        return [
            (modelo, [c for c in restricoes if c.name != 'dominio_principal_unico_por_cliente'])
            for modelo, restricoes in super().get_constraints()
        ]

    def save(self, *args, **kwargs):
        from . import dominios
        self.dominio = dominios.normalizar(self.dominio)
        super().save(*args, **kwargs)


class ProvisionamentoLog(models.Model):
    STATUS_CHOICES = [
        ('pendente', 'Pendente'),
        ('executando', 'Executando'),
        ('concluido', 'Concluído'),
        ('erro', 'Erro'),
    ]

    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name='logs')
    etapa = models.CharField(max_length=100)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pendente')
    mensagem = models.TextField(blank=True)
    iniciado_em = models.DateTimeField(auto_now_add=True)
    concluido_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Log de Provisionamento'
        verbose_name_plural = 'Logs de Provisionamento'
        ordering = ['iniciado_em']

    def __str__(self):
        return f'{self.cliente.slug} — {self.etapa} ({self.status})'


class AtualizacaoVersao(models.Model):
    STATUS_CHOICES = [
        ('agendada', 'Agendada'),
        ('executando', 'Executando'),
        ('concluida', 'Concluída'),
        ('revertida', 'Revertida'),
        ('erro', 'Erro'),
    ]

    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name='atualizacoes')
    versao_anterior = models.CharField(max_length=20)
    versao_nova = models.CharField(max_length=20)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='agendada')
    iniciada_em = models.DateTimeField(auto_now_add=True)
    concluida_em = models.DateTimeField(null=True, blank=True)
    iniciada_por = models.ForeignKey('auth.User', null=True, on_delete=models.SET_NULL)
    mensagem = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Atualização de Versão'
        verbose_name_plural = 'Atualizações de Versão'
        ordering = ['-iniciada_em']

    def __str__(self):
        return f'{self.cliente.slug}: {self.versao_anterior} → {self.versao_nova}'


class VersaoAgente(models.Model):
    """Catálogo mestre de versões do SyncAgent/PDV Local (pdv-local) — global,
    não por cliente: download_url/sha256 apontam pro mesmo artefato do GitHub
    Releases pra todo mundo. Por cliente só varia qual subconjunto está
    permitido (ver Cliente.versoes_permitidas)."""

    versao = models.CharField(max_length=20, unique=True)
    erp_minimo = models.CharField(
        max_length=20, blank=True,
        verbose_name='Versão mínima do ERP exigida',
        help_text='Comparação semver X.Y.Z (mesmo formato de Cliente.versao_erp). Em branco = '
        'sem requisito de versão do ERP.',
    )
    download_url = models.URLField(max_length=500)
    sha256 = models.CharField(
        max_length=64,
        validators=[sha256_hex_validator],
        help_text='Hash SHA256 do ZIP em hexadecimal (64 caracteres) — abra o arquivo .sha256 '
        'publicado no Release e cole o conteúdo dele aqui, não a URL do arquivo.',
    )
    release_notes = models.TextField(blank=True)
    ativo = models.BooleanField(
        default=True,
        help_text='Desmarque para aposentar uma versão do catálogo (ex.: recall por bug) sem '
        'apagar histórico. Uma versão inativa nunca é enviada num push novo, mesmo que ainda '
        'esteja na curadoria de algum cliente.',
    )
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Versão do Agente (SyncAgent/PDV)'
        verbose_name_plural = 'Catálogo de Versões do Agente'
        ordering = ['-criado_em']

    def __str__(self):
        return self.versao


class SincronizacaoVersoesAgente(models.Model):
    """Log de cada push do CP pro erp de um cliente com as versões
    atualmente permitidas — mesmo padrão de auditoria de AtualizacaoVersao."""

    STATUS_CHOICES = [
        ('enviando', 'Enviando'),
        ('concluida', 'Concluída'),
        ('erro', 'Erro'),
    ]

    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name='sincronizacoes_versoes')
    versoes_enviadas = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='enviando')
    iniciada_em = models.DateTimeField(auto_now_add=True)
    concluida_em = models.DateTimeField(null=True, blank=True)
    resposta_http_status = models.PositiveIntegerField(null=True, blank=True)
    mensagem_erro = models.TextField(blank=True)
    log = models.TextField(
        blank=True, default='',
        verbose_name='Log da sincronização',
        help_text='Passo a passo do que foi feito — preenchido linha a linha enquanto roda.',
    )
    iniciada_por = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+', verbose_name='Iniciada por',
        help_text='Quem clicou em "Sincronizar Versões". Vazio = push automático (curadoria/catálogo mudou).',
    )

    class Meta:
        verbose_name = 'Sincronização de Versões (CP → ERP)'
        verbose_name_plural = 'Sincronizações de Versões (CP → ERP)'
        ordering = ['-iniciada_em']

    def __str__(self):
        return f'{self.cliente.slug} — {self.status} em {self.iniciada_em:%d/%m/%Y %H:%M}'


class InstalacaoAgente(models.Model):
    """Cache no CP das SyncInstallation do erp de um cliente (uma por loja/
    máquina). Reconciliado (full-sync) a cada coleta via GET /v1/cp/status —
    ver registry.cp_pull.ColetorVersoes. Só leitura no admin."""

    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name='instalacoes_agente')
    instance_id = models.CharField(max_length=120)
    installation_label = models.CharField(max_length=128, blank=True, verbose_name='Instalação')
    agent_version = models.CharField(max_length=80, blank=True, verbose_name='Versão do SyncAgent/PDV')
    last_seen_at = models.DateTimeField(null=True, blank=True, verbose_name='Visto por último')
    active = models.BooleanField(default=True, verbose_name='Ativa')
    connectivity = models.CharField(max_length=20, blank=True, verbose_name='Conectividade')
    # Pedido de atualização pendente no ERP (SyncInstallation.pending_update_*),
    # lido do /v1/cp/status. Vazio = nenhum pedido (ou ERP antigo, sem os campos).
    # O pedido nasce no botão "⇪ Atualizar" (registry.cp_atualizacao_agente).
    atualizacao_pendente_versao = models.CharField(
        max_length=80, blank=True, verbose_name='Atualização pendente para')
    atualizacao_pendente_modo = models.CharField(
        max_length=10, blank=True, verbose_name='Modo da atualização pendente',
        help_text='confirm = a loja confirma no Tray (ou instala sozinho em 5 min); auto = imediata.')
    atualizacao_pendente_em = models.DateTimeField(null=True, blank=True, verbose_name='Pedida em')
    atualizacao_pendente_apresentada_em = models.DateTimeField(
        null=True, blank=True, verbose_name='Aviso mostrado na loja em')
    atualizacao_pendente_agendada_para = models.DateTimeField(
        null=True, blank=True, verbose_name='Agendada pela loja para')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Instalação do SyncAgent/PDV'
        verbose_name_plural = 'Instalações do SyncAgent/PDV'
        db_table = 'registry_instalacaoagente'
        unique_together = [('cliente', 'instance_id')]
        ordering = ['installation_label', 'instance_id']

    def __str__(self):
        return f'{self.cliente.slug} — {self.installation_label or self.instance_id} ({self.agent_version or "?"})'


class ConfiguracaoEmail(models.Model):
    email_host = models.CharField(max_length=200, verbose_name='Servidor SMTP')
    email_port = models.PositiveIntegerField(default=587, verbose_name='Porta')
    email_use_tls = models.BooleanField(default=True, verbose_name='Usar TLS')
    email_verificar_ssl = models.BooleanField(default=True, verbose_name='Verificar SSL', help_text='Desative se o certificado do servidor não corresponder ao hostname.')
    email_host_user = models.CharField(max_length=200, verbose_name='Usuário SMTP')
    email_host_password = models.CharField(max_length=200, verbose_name='Senha SMTP')
    default_from_email = models.EmailField(verbose_name='E-mail remetente padrão')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuração de E-mail'
        verbose_name_plural = 'Configuração de E-mail'

    def __str__(self):
        return f'{self.email_host_user} via {self.email_host}:{self.email_port}'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def obter(cls):
        return cls.objects.filter(pk=1).first()


class ConfiguracaoCloudflare(models.Model):
    cf_api_token = models.CharField(max_length=500, verbose_name='API Token', help_text='Token com permissões Zone:Read + DNS:Edit + Account:Cloudflare Tunnel:Edit em All Accounts.')
    tunnel_name = models.CharField(max_length=200, blank=True, verbose_name='Nome do Tunnel', help_text='Nome do Cloudflare Tunnel (deixe vazio para usar o primeiro tunnel ativo encontrado).')
    server_ip = models.GenericIPAddressField(null=True, blank=True, verbose_name='IP do Servidor (legado)', help_text='Não utilizado — mantido apenas para referência.')
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuração Cloudflare'
        verbose_name_plural = 'Configuração Cloudflare'

    def __str__(self):
        return f'Cloudflare — {self.server_ip}'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def obter(cls):
        return cls.objects.filter(pk=1).first()


class ConfiguracaoArmazenamento(models.Model):
    """Conexão S3 (RustFS) onde ficam os backups dos clientes. Singleton (pk=1).

    Configurada em Admin > Configurações > Armazenamento. A chave secreta é guardada
    criptografada (`registry.cripto`); `status_conexao` é o sinalizador mostrado no admin.
    """
    STATUS_CHOICES = [
        ('nao_testado', 'Não testado'),
        ('conectado', 'Conectado'),
        ('atencao', 'Atenção'),
        ('erro', 'Erro'),
    ]
    endpoint = models.CharField(
        'Endpoint de acesso', max_length=300,
        help_text='Endereço usado pelo CP e pelos nós para enviar/baixar os backups. Ex.: http://rustfs-s3:9000 (rede interna do Swarm).',
    )
    endpoint_publico = models.CharField(
        'Endpoint público', max_length=300, blank=True,
        help_text='Endereço alcançável pelo navegador, usado nos links de download. Ex.: https://s3.ararasuite.com.br. Vazio = usa o endpoint de acesso.',
    )
    bucket = models.CharField('Bucket', max_length=100, default='cp-backups')
    access_key = models.CharField('Access key', max_length=200)
    secret_key_cifrada = models.TextField('Secret key (cifrada)', blank=True)
    regiao = models.CharField('Região', max_length=50, default='us-east-1')
    atualizado_em = models.DateTimeField(auto_now=True)

    status_conexao = models.CharField('Status da conexão', max_length=20, choices=STATUS_CHOICES, default='nao_testado')
    status_mensagem = models.TextField('Detalhe do status', blank=True)
    verificado_em = models.DateTimeField('Verificado em', null=True, blank=True)

    class Meta:
        verbose_name = 'Configuração de Armazenamento'
        verbose_name_plural = 'Configuração de Armazenamento'

    def __str__(self):
        return f'{self.bucket} em {self.endpoint}'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def obter(cls):
        return cls.objects.filter(pk=1).first()

    @property
    def secret_key(self):
        from .cripto import decifrar
        return decifrar(self.secret_key_cifrada)

    def definir_secret(self, valor):
        from .cripto import cifrar
        self.secret_key_cifrada = cifrar(valor)

    @property
    def completa(self):
        return bool(self.endpoint and self.bucket and self.access_key and self.secret_key_cifrada)


class ConfiguracaoAtualizacao(models.Model):
    """Verificação de atualizações do próprio CP pelo Docker Hub. Singleton (pk=1).

    Configurada em Admin > Configurações > Verificar Atualizações. O token do Docker Hub é
    guardado criptografado (`registry.cripto`). Também guarda o cache da última consulta e o
    registro da última atualização iniciada pelo painel.
    """
    STATUS_CHOICES = [
        ('nao_testado', 'Não verificado'),
        ('conectado', 'Conectado'),
        ('erro', 'Erro'),
    ]
    repositorio = models.CharField(
        'Repositório no Docker Hub', max_length=200, default='emporioautomacao/ararasuite-cp',
        help_text='Imagem do CP, no formato usuario/repositorio.',
    )
    dockerhub_usuario = models.CharField(
        'Usuário do Docker Hub', max_length=200, blank=True,
        help_text='Vazio = acesso anônimo (só funciona para repositório público).',
    )
    dockerhub_token_cifrado = models.TextField('Token do Docker Hub (cifrado)', blank=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    status_conexao = models.CharField('Status da conexão', max_length=20, choices=STATUS_CHOICES, default='nao_testado')
    status_mensagem = models.TextField('Detalhe do status', blank=True)
    verificado_em = models.DateTimeField('Verificado em', null=True, blank=True)
    versao_disponivel = models.CharField('Versão disponível', max_length=30, blank=True)
    versoes_recentes = models.JSONField('Versões recentes', default=list, blank=True)

    atualizacao_alvo = models.CharField('Versão da última atualização', max_length=30, blank=True)
    atualizacao_iniciada_em = models.DateTimeField('Atualização iniciada em', null=True, blank=True)
    atualizacao_iniciada_por = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
        verbose_name='Atualização iniciada por',
    )
    atualizacao_container = models.CharField('Container da atualização', max_length=100, blank=True)
    atualizacao_tag_anterior = models.CharField(
        'Tag do web antes da atualização', max_length=100, blank=True,
        help_text="Se era 'latest', o stack acompanha a latest e não precisa ajustar CP_VERSION.",
    )

    class Meta:
        verbose_name = 'Verificar Atualizações'
        verbose_name_plural = 'Verificar Atualizações'

    def __str__(self):
        return f'Atualizações de {self.repositorio}'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def obter(cls):
        return cls.objects.filter(pk=1).first()

    @property
    def dockerhub_token(self):
        from .cripto import decifrar
        return decifrar(self.dockerhub_token_cifrado)

    def definir_token(self, valor):
        from .cripto import cifrar
        self.dockerhub_token_cifrado = cifrar(valor)


class BackupCliente(models.Model):
    STATUS_CHOICES = [
        ('em_andamento', 'Em andamento'),
        ('concluido', 'Concluído'),
        ('erro', 'Erro'),
    ]
    ORIGEM_CHOICES = [
        ('automatico', 'Automático'),
        ('manual', 'Importado manualmente'),
        ('migracao', 'Migração de servidor'),
        ('destruicao', 'Backup final antes da destruição'),
    ]
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name='backups')
    criado_em = models.DateTimeField(auto_now_add=True)
    arquivo_path = models.CharField(max_length=500, blank=True)
    tamanho_bytes = models.BigIntegerField(default=0)
    versao_erp = models.CharField(
        max_length=20, blank=True, verbose_name='Versão do ERP no backup',
        help_text='Vazio = desconhecida (backups antigos ou importados sem stack.yml).',
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='em_andamento')
    progresso = models.PositiveSmallIntegerField(default=0)
    restaurando = models.BooleanField(default=False)
    mensagem = models.TextField(blank=True)
    origem = models.CharField(max_length=20, choices=ORIGEM_CHOICES, default='automatico')
    mensagem_restauracao = models.TextField(blank=True)
    no = models.CharField('nó do Swarm', max_length=100, blank=True)
    log = models.TextField('log do backup', blank=True)
    log_restauracao = models.TextField('log da restauração', blank=True)
    restauracao_iniciada_em = models.DateTimeField('restauração iniciada em', null=True, blank=True)
    atividade_em = models.DateTimeField(
        'última atividade', null=True, blank=True,
        help_text='Heartbeat: renovado a cada linha de log e a cada pulso de um comando longo.',
    )
    sha256 = models.CharField('SHA-256 do arquivo', max_length=64, blank=True)
    replicas_restauracao = models.JSONField(
        'réplicas antes da restauração', null=True, blank=True,
        help_text='{"web": n, "cron": n|null} — devolvidas ao terminar ou interromper a restauração.',
    )

    class Meta:
        verbose_name = 'Backup'
        verbose_name_plural = 'Backups'
        ordering = ['-criado_em']

    def __str__(self):
        return f'Backup {self.cliente.slug} {self.criado_em:%d/%m/%Y %H:%M}'

    @property
    def tamanho_fmt(self):
        if self.tamanho_bytes < 1024 * 1024:
            return f'{self.tamanho_bytes / 1024:.1f} KB'
        return f'{self.tamanho_bytes / 1024 / 1024:.1f} MB'


class DestruicaoCliente(models.Model):
    """Pedido de destruição de um cliente e o arquivo do backup final (registry/destruicao.py).

    Sobrevive ao `Cliente` (FK SET_NULL + cópia dos dados de identificação): é o que resta do
    cliente depois de destruído. O backup final fica em `arquivados/` no bucket e o registro só
    pode ser apagado (levando o objeto junto) depois de `arquivado_ate`.
    """
    DIAS_ARQUIVO = 90
    STATUS_CHOICES = [
        ('backup', 'Fazendo o backup final'),
        ('destruindo', 'Destruindo'),
        ('concluida', 'Concluída (backup arquivado)'),
        ('erro', 'Falhou (cliente mantido)'),
        ('cancelada', 'Cancelada (cliente mantido)'),
    ]
    STATUS_ATIVOS = ('backup', 'destruindo')

    cliente = models.ForeignKey(
        Cliente, null=True, blank=True, on_delete=models.SET_NULL, related_name='destruicoes',
    )
    cliente_uuid = models.UUIDField('ID do cliente')
    slug = models.CharField(max_length=50)
    nome = models.CharField(max_length=200)
    cnpj = models.CharField(max_length=18, blank=True)
    email_contato = models.CharField('e-mail de contato', max_length=254, blank=True)
    plano = models.CharField(max_length=100, blank=True)
    regiao = models.CharField('região', max_length=50, blank=True)
    versao_erp = models.CharField('versão do ERP', max_length=20, blank=True)

    motivo = models.TextField()
    solicitada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
    )
    solicitada_por_nome = models.CharField('solicitada por (usuário)', max_length=150, blank=True)
    solicitada_em = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='backup')

    backup = models.ForeignKey(
        BackupCliente, null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
    )
    sem_backup = models.BooleanField(
        default=False, help_text='Cliente nunca ativado (sem banco nem arquivos): destruído sem backup.',
    )
    arquivo_path = models.CharField('arquivo do backup final', max_length=500, blank=True)
    tamanho_bytes = models.BigIntegerField(default=0)
    sha256 = models.CharField('SHA-256 do arquivo', max_length=64, blank=True)
    avisos_backup = models.TextField('avisos do backup', blank=True)
    replicas_app = models.JSONField(
        'réplicas antes da destruição', null=True, blank=True,
        help_text='{"web": n, "cron": n|null} — devolvidas se o backup falhar ou o pedido for cancelado.',
    )

    concluida_em = models.DateTimeField(null=True, blank=True)
    arquivado_ate = models.DateField(
        'arquivado até', null=True, blank=True,
        help_text='O registro e o backup final só podem ser apagados depois desta data.',
    )
    mensagem = models.TextField(blank=True)
    log = models.TextField(blank=True)
    atividade_em = models.DateTimeField('última atividade', null=True, blank=True)

    class Meta:
        verbose_name = 'Cliente destruído'
        verbose_name_plural = 'Clientes destruídos'
        ordering = ['-solicitada_em']
        constraints = [
            models.UniqueConstraint(
                fields=['cliente'], condition=models.Q(status__in=('backup', 'destruindo')),
                name='destruicao_unica_ativa_por_cliente',
            ),
        ]

    def __str__(self):
        return f'Destruição {self.slug} ({self.get_status_display()})'

    @property
    def tamanho_fmt(self):
        from .log_operacao import fmt_bytes
        return fmt_bytes(self.tamanho_bytes)


class VerificacaoSaude(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name='verificacoes_saude')
    verificado_em = models.DateTimeField(auto_now_add=True)
    status_http = models.PositiveIntegerField(default=0)
    latencia_ms = models.PositiveIntegerField(null=True, blank=True)
    online = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'Verificação de Saúde'
        verbose_name_plural = 'Verificações de Saúde'
        ordering = ['-verificado_em']
        get_latest_by = 'verificado_em'
        db_table = 'registry_verificacao_saude'

    def __str__(self):
        return f'{self.cliente.slug} — {"OK" if self.online else "FALHA"} em {self.verificado_em:%d/%m %H:%M}'


class MigracaoCliente(models.Model):
    """Migração do stack de um cliente para outro nó do Swarm.

    Máquina de estados descrita em `docs/registry/migracao-cliente-entre-servidores.md`. Só há uma
    migração ativa por cliente (constraint). `ponto_sem_volta_em` preenchido = o destino foi aberto
    ao tráfego e a volta automática deixa de ser permitida.
    """
    STATUS_CHOICES = [
        ('verificando', 'Verificando'),
        ('congelando', 'Parando o ERP na origem'),
        ('manifestando', 'Inventariando a origem'),
        ('backup', 'Gerando backup'),
        ('implantando_destino', 'Implantando no destino'),
        ('restaurando', 'Restaurando no destino'),
        ('conferindo', 'Conferindo integridade'),
        ('testando', 'Testando no destino'),
        ('abrindo', 'Abrindo o destino ao tráfego'),
        ('concluida', 'Concluída'),
        ('revertendo', 'Voltando para a origem'),
        ('revertida', 'Revertida (cliente na origem)'),
        ('falhou_sem_alteracao', 'Recusada nas verificações'),
        ('exige_intervencao', 'Exige intervenção'),
    ]
    STATUS_FINAIS = ('concluida', 'revertida', 'falhou_sem_alteracao', 'exige_intervencao')
    # Até `testando` (inclusive) a volta automática é segura; a partir de `abrindo`, não.
    STATUS_ANTES_DO_PONTO_SEM_VOLTA = (
        'verificando', 'congelando', 'manifestando', 'backup', 'implantando_destino',
        'restaurando', 'conferindo', 'testando',
    )

    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name='migracoes')
    host_origem = models.ForeignKey(HostInfraestrutura, on_delete=models.PROTECT, related_name='+')
    host_destino = models.ForeignKey(HostInfraestrutura, on_delete=models.PROTECT, related_name='+')
    regiao_origem = models.CharField(max_length=20)
    regiao_destino = models.CharField(max_length=20)
    no_origem = models.CharField('nó de origem', max_length=100, blank=True)
    no_destino = models.CharField('nó de destino', max_length=100, blank=True)
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='verificando')
    host_trocado = models.BooleanField(
        default=False, help_text='O stack já foi implantado no destino (a volta precisa reimplantar na origem).',
    )
    replicas_web = models.PositiveSmallIntegerField(null=True, blank=True)
    replicas_cron = models.PositiveSmallIntegerField(null=True, blank=True)
    versao_erp = models.CharField(max_length=20, blank=True)
    backup = models.ForeignKey('BackupCliente', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    verificacoes = models.JSONField(default=dict, blank=True)
    manifesto_origem = models.JSONField(null=True, blank=True)
    manifesto_destino = models.JSONField(null=True, blank=True)
    volumes_residuais = models.JSONField(null=True, blank=True)
    log = models.TextField(blank=True)
    mensagem_erro = models.TextField(blank=True)
    atividade_em = models.DateTimeField(null=True, blank=True)
    iniciada_por = models.ForeignKey('auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    iniciada_em = models.DateTimeField(auto_now_add=True)
    ponto_sem_volta_em = models.DateTimeField(null=True, blank=True)
    concluida_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Migração de servidor'
        verbose_name_plural = 'Migrações de servidor'
        ordering = ['-iniciada_em']
        constraints = [
            models.UniqueConstraint(
                fields=['cliente'],
                condition=~models.Q(status__in=['concluida', 'revertida', 'falhou_sem_alteracao', 'exige_intervencao']),
                name='migracao_unica_ativa_por_cliente',
            ),
        ]

    def __str__(self):
        return f'Migração {self.cliente.slug}: {self.regiao_origem} → {self.regiao_destino}'

    @property
    def ativa(self):
        return self.status not in self.STATUS_FINAIS
