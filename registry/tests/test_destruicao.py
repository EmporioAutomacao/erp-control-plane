"""Trava de segurança da destruição de cliente (registry/destruicao.py)."""
import tempfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from registry import destruicao
from registry.models import BackupCliente, Cliente, DestruicaoCliente, Plano
from registry.tasks import task_backup_cliente
from registry.tests.helpers_storage import instalar_fake_bucket

SENHA = 'SenhaSegura123!'


class FakeMotor:
    destruidos = []
    falhar = False

    def __init__(self, cliente):
        self.cliente = cliente

    def destruir(self):
        if FakeMotor.falhar:
            raise RuntimeError('docker fora do ar')
        FakeMotor.destruidos.append(self.cliente.slug)
        self.cliente.delete()


class _Base(TestCase):
    def setUp(self):
        cache.clear()
        FakeMotor.destruidos = []
        FakeMotor.falhar = False
        self.user = get_user_model().objects.create_superuser('root', 'root@example.com', SENHA)
        self.plano = Plano.objects.create(slug='basico-dst', nome='Basico Dst', preco_mensal='0.00')
        self.cliente = Cliente.objects.create(
            slug='acme', nome='Acme', cnpj='11.222.333/0001-44', email_contato='acme@example.com',
            subdominio='acme.ararasuite.com.br', plano=self.plano, status='ativo',
            data_ativacao=timezone.localdate(), versao_erp='1.2.3',
        )
        self.c = Client()
        self.c.force_login(self.user)
        self.url = reverse('admin:registry_cliente_destruir', args=[self.cliente.pk])
        self.p = {}
        alvos = {
            'configurado': ('registry.storage_backup.configurado', {'return_value': True}),
            'motor': ('registry.provisioning.MotorProvisionamento', {'new': FakeMotor}),
            'replicas': ('registry.tasks._replicas_app', {'return_value': {'web': 2, 'cron': 1}}),
            'parar': ('registry.tasks._parar_app', {}),
            'religar': ('registry.tasks._religar_app', {}),
            'iniciar_backup': ('registry.tasks.task_iniciar_backup_cliente.delay', {}),
            'iniciar': ('registry.tasks.task_destruicao_iniciar.delay', {}),
            'executar': ('registry.tasks.task_destruicao_executar.delay', {}),
        }
        for nome, (alvo, kw) in alvos.items():
            patcher = patch(alvo, **kw)
            self.p[nome] = patcher.start()
            self.addCleanup(patcher.stop)

    def postar(self, **dados):
        base = {'motivo': 'Cliente cancelou o contrato', 'confirmacao': 'acme', 'senha': SENHA}
        base.update(dados)
        with self.captureOnCommitCallbacks(execute=True):
            return self.c.post(self.url, base)

    def pedir(self):
        self.postar()
        return DestruicaoCliente.objects.get()

    def concluir_backup(self, d, **campos):
        dados = {'status': 'concluido', 'arquivo_path': 's3://arquivados/acme/x/backup.tar.gz',
                 'sha256': 'a' * 64, 'tamanho_bytes': 2048, 'versao_erp': '1.2.4'}
        dados.update(campos)
        BackupCliente.objects.filter(pk=d.backup_id).update(**dados)


class PedidoTests(_Base):
    def test_get_mostra_a_confirmacao(self):
        html = self.c.get(self.url).content.decode()
        self.assertIn('backup final', html)
        self.assertIn('name="senha"', html)
        self.assertIn('90 dias', html)

    def test_senha_errada_nao_faz_nada(self):
        r = self.postar(senha='errada')
        self.assertContains(r, 'Senha incorreta')
        self.assertFalse(DestruicaoCliente.objects.exists())
        self.assertFalse(BackupCliente.objects.exists())
        self.p['iniciar'].assert_not_called()

    def test_slug_errado_ou_sem_motivo_nao_faz_nada(self):
        self.assertContains(self.postar(confirmacao='acm'), 'Digite exatamente o slug')
        self.assertContains(self.postar(motivo='  '), 'Informe o motivo')
        self.assertFalse(DestruicaoCliente.objects.exists())

    def test_cinco_senhas_erradas_bloqueiam_mesmo_a_certa(self):
        for _ in range(destruicao.TENTATIVAS_SENHA):
            self.postar(senha='errada')
        r = self.postar()
        self.assertContains(r, 'Muitas senhas incorretas')
        self.assertFalse(DestruicaoCliente.objects.exists())

    def test_staff_sem_permissao_e_recusado(self):
        staff = get_user_model().objects.create_user('op', 'op@example.com', SENHA, is_staff=True)
        staff.user_permissions.add(*Permission.objects.filter(codename__in=['view_cliente', 'change_cliente']))
        self.c.force_login(staff)
        self.postar()
        self.assertFalse(DestruicaoCliente.objects.exists())
        self.assertTrue(Cliente.objects.filter(pk=self.cliente.pk).exists())

    def test_staff_com_permissao_pode(self):
        staff = get_user_model().objects.create_user('op', 'op@example.com', SENHA, is_staff=True)
        staff.user_permissions.add(*Permission.objects.filter(
            codename__in=['view_cliente', 'change_cliente', 'destruir_cliente']))
        self.c.force_login(staff)
        self.postar()
        self.assertEqual(DestruicaoCliente.objects.get().solicitada_por_nome, 'op')

    def test_pedido_valido_dispara_o_backup_final_sem_destruir(self):
        r = self.postar()
        d = DestruicaoCliente.objects.get()
        self.assertRedirects(r, reverse('admin:registry_destruicaocliente_change', args=[d.pk]),
                             fetch_redirect_response=False)
        self.assertEqual(d.status, 'backup')
        self.assertEqual((d.slug, d.cnpj, d.cliente_uuid, d.motivo), (
            'acme', '11.222.333/0001-44', self.cliente.pk, 'Cliente cancelou o contrato'))
        self.assertEqual(d.backup.origem, 'destruicao')
        self.p['iniciar'].assert_called_once_with(d.pk)
        self.assertTrue(Cliente.objects.filter(pk=self.cliente.pk).exists())
        self.assertEqual(FakeMotor.destruidos, [])

    def test_sem_armazenamento_e_recusado(self):
        self.p['configurado'].return_value = False
        r = self.postar()
        self.assertContains(r, 'Armazenamento de backups não configurado')
        self.assertFalse(DestruicaoCliente.objects.exists())

    def test_segundo_pedido_e_recusado(self):
        self.pedir()
        self.postar()
        self.assertEqual(DestruicaoCliente.objects.count(), 1)

    def test_nao_ha_mais_destruicao_em_lote_nem_excluir_do_django(self):
        html = self.c.get(reverse('admin:registry_cliente_changelist')).content.decode()
        self.assertNotIn('acao_destruir', html)
        self.assertNotIn('delete_selected', html)
        r = self.c.get(reverse('admin:registry_cliente_delete', args=[self.cliente.pk]))
        self.assertEqual(r.status_code, 403)


class FluxoTests(_Base):
    def test_iniciar_para_o_erp_e_despacha_o_backup(self):
        d = self.pedir()
        destruicao.iniciar(d.pk)
        d.refresh_from_db()
        self.p['parar'].assert_called_once_with('acme')
        self.assertEqual(d.replicas_app, {'web': 2, 'cron': 1})
        self.p['iniciar_backup'].assert_called_once_with(str(self.cliente.pk), d.backup_id, destruicao_id=d.pk)

    def test_backup_ok_destroi_e_arquiva_por_90_dias(self):
        d = self.pedir()
        destruicao.iniciar(d.pk)
        self.concluir_backup(d)
        destruicao.backup_terminado(d.pk)
        d.refresh_from_db()
        self.assertEqual(FakeMotor.destruidos, ['acme'])
        self.assertFalse(Cliente.objects.filter(pk=d.cliente_uuid).exists())
        self.assertEqual(d.status, 'concluida')
        self.assertIsNone(d.cliente_id)
        self.assertEqual(d.arquivo_path, 's3://arquivados/acme/x/backup.tar.gz')
        self.assertEqual((d.sha256, d.tamanho_bytes, d.versao_erp), ('a' * 64, 2048, '1.2.4'))
        self.assertEqual(d.arquivado_ate, timezone.localdate() + timedelta(days=90))
        self.p['religar'].assert_not_called()

    def test_backup_com_erro_religa_e_mantem_o_cliente(self):
        d = self.pedir()
        destruicao.iniciar(d.pk)
        self.concluir_backup(d, status='erro', mensagem='bucket fora do ar')
        destruicao.backup_terminado(d.pk)
        d.refresh_from_db()
        self.assertEqual(d.status, 'erro')
        self.assertIn('NÃO foi destruído', d.mensagem)
        self.p['religar'].assert_called_once_with('acme', {'web': 2, 'cron': 1})
        self.assertTrue(Cliente.objects.filter(pk=self.cliente.pk).exists())
        self.assertEqual(FakeMotor.destruidos, [])

    def test_backup_sem_o_banco_nao_serve(self):
        d = self.pedir()
        destruicao.iniciar(d.pk)
        self.concluir_backup(d, mensagem='pg_dump falhou (codigo 1): senha')
        destruicao.backup_terminado(d.pk)
        d.refresh_from_db()
        self.assertEqual(d.status, 'erro')
        self.assertEqual(FakeMotor.destruidos, [])

    def test_backup_fora_do_bucket_ou_sem_hash_nao_serve(self):
        for campos in ({'arquivo_path': '/opt/local.tar.gz'}, {'sha256': ''}):
            DestruicaoCliente.objects.all().delete()
            BackupCliente.objects.all().delete()
            d = self.pedir()
            self.concluir_backup(d, **campos)
            destruicao.backup_terminado(d.pk)
            d.refresh_from_db()
            self.assertEqual(d.status, 'erro', campos)
        self.assertEqual(FakeMotor.destruidos, [])

    def test_falha_ao_destruir_fica_em_erro(self):
        FakeMotor.falhar = True
        d = self.pedir()
        self.concluir_backup(d)
        with self.assertRaises(RuntimeError):
            destruicao.backup_terminado(d.pk)
        d.refresh_from_db()
        self.assertEqual(d.status, 'erro')
        self.assertIn('docker fora do ar', d.mensagem)

    def test_cancelar_religa_e_ignora_o_fim_do_backup(self):
        d = self.pedir()
        destruicao.iniciar(d.pk)
        r = self.c.post(reverse('admin:registry_destruicaocliente_cancelar', args=[d.pk]))
        self.assertEqual(r.status_code, 302)
        d.refresh_from_db()
        self.assertEqual(d.status, 'cancelada')
        self.p['religar'].assert_called_once_with('acme', {'web': 2, 'cron': 1})
        self.assertEqual(BackupCliente.objects.get(pk=d.backup_id).status, 'erro')
        self.concluir_backup(d)
        destruicao.backup_terminado(d.pk)
        self.assertEqual(FakeMotor.destruidos, [])
        self.assertTrue(Cliente.objects.filter(pk=self.cliente.pk).exists())

    def test_cliente_nunca_ativado_e_destruido_sem_backup(self):
        Cliente.objects.filter(pk=self.cliente.pk).update(status='erro_provisao', data_ativacao=None)
        self.p['configurado'].return_value = False  # nem precisa de armazenamento
        self.postar()
        d = DestruicaoCliente.objects.get()
        self.assertTrue(d.sem_backup)
        self.assertIsNone(d.backup_id)
        self.p['executar'].assert_called_once_with(d.pk)
        destruicao.executar(d.pk)
        d.refresh_from_db()
        self.assertEqual(d.status, 'concluida')
        self.assertEqual(FakeMotor.destruidos, ['acme'])

    def test_operacoes_bloqueadas_durante_a_destruicao(self):
        self.pedir()
        with patch('registry.tasks.task_provisionar_cliente.delay') as reprov:
            self.c.get(reverse('admin:registry_cliente_reprovisionar', args=[self.cliente.pk]))
        reprov.assert_not_called()
        html = self.c.get(reverse('admin:registry_cliente_change', args=[self.cliente.pk])).content.decode()
        self.assertIn('Destruição em andamento', html)
        self.assertNotIn('name="status"', html)

    def test_reativar_e_adiado_durante_a_destruicao(self):
        from registry.tasks import task_reativar_cliente
        self.pedir()
        with patch('registry.tasks.task_reativar_cliente.apply_async') as adiar, \
                patch('registry.provisioning.MotorProvisionamento') as motor:
            task_reativar_cliente(str(self.cliente.pk))
        adiar.assert_called_once()
        motor.assert_not_called()


class ArquivoTests(_Base):
    def setUp(self):
        super().setUp()
        self.bucket = instalar_fake_bucket(self)
        d = self.pedir()
        self.concluir_backup(d)
        destruicao.backup_terminado(d.pk)
        self.d = DestruicaoCliente.objects.get()
        objeto = self.bucket.dir / 'arquivados/acme/x/backup.tar.gz'
        objeto.parent.mkdir(parents=True)
        objeto.write_bytes(b'x')

    def test_nao_apaga_antes_de_90_dias(self):
        with self.assertRaises(destruicao.Recusa):
            destruicao.apagar_arquivo(self.d)
        r = self.c.get(reverse('admin:registry_destruicaocliente_delete', args=[self.d.pk]))
        self.assertEqual(r.status_code, 403)
        self.assertTrue(self.bucket.existe(self.d.arquivo_path))

    def test_depois_do_prazo_superusuario_apaga_registro_e_objeto(self):
        DestruicaoCliente.objects.filter(pk=self.d.pk).update(arquivado_ate=timezone.localdate() - timedelta(days=1))
        r = self.c.post(reverse('admin:registry_destruicaocliente_delete', args=[self.d.pk]), {'post': 'yes'})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(DestruicaoCliente.objects.exists())
        self.assertFalse(self.bucket.existe('s3://arquivados/acme/x/backup.tar.gz'))

    def test_pagina_e_download(self):
        html = self.c.get(reverse('admin:registry_destruicaocliente_change', args=[self.d.pk])).content.decode()
        self.assertIn('Cliente cancelou o contrato', html)
        self.assertIn('não pode ser apagado antes disso', html)
        r = self.c.get(reverse('admin:registry_destruicaocliente_baixar', args=[self.d.pk]))
        self.assertEqual(r['Location'], 'http://fake-bucket/arquivados/acme/x/backup.tar.gz')

    def test_staff_sem_permissao_nao_ve_o_arquivo(self):
        staff = get_user_model().objects.create_user('op', 'op@example.com', SENHA, is_staff=True)
        self.c.force_login(staff)
        r = self.c.get(reverse('admin:registry_destruicaocliente_baixar', args=[self.d.pk]))
        self.assertEqual(r.status_code, 404)


class ChaveDoBackupFinalTests(TestCase):
    """O backup final vai para `arquivados/`, fora do prefixo que a retenção poda, e avisa a destruição."""

    def setUp(self):
        plano = Plano.objects.create(slug='basico-chave', nome='Basico Chave', preco_mensal='0.00')
        self.cliente = Cliente.objects.create(
            slug='acme', nome='Acme', cnpj='11.222.333/0001-44', email_contato='acme@example.com',
            subdominio='acme.ararasuite.com.br', plano=plano, status='ativo',
        )
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict('os.environ', {'CP_BACKUP_DIR': tmp.name,
                                        'CLIENTES_BASE_PATH': str(Path(tmp.name) / 'cfg')})
        env.start()
        self.addCleanup(env.stop)
        (Path(tmp.name) / 'cfg' / 'acme').mkdir(parents=True)
        (Path(tmp.name) / 'cfg' / 'acme' / '.env').write_text('X=1', encoding='utf-8')
        run = patch('subprocess.run', side_effect=lambda cmd, **kw: SimpleNamespace(stdout='', stderr=b'', returncode=0))
        run.start()
        self.addCleanup(run.stop)
        self.bucket = instalar_fake_bucket(self)

    def test_chave_em_arquivados_e_aviso(self):
        b = BackupCliente.objects.create(cliente=self.cliente, origem='destruicao')
        with patch('registry.tasks.task_destruicao_backup_terminado.apply_async') as aviso:
            task_backup_cliente(str(self.cliente.pk), b.pk, destruicao_id=7)
        b.refresh_from_db()
        self.assertTrue(b.arquivo_path.startswith(f's3://arquivados/acme/{self.cliente.pk}/backup_acme_'), b.arquivo_path)
        self.assertEqual(self.bucket.arquivos('clientes'), [])
        aviso.assert_called_once_with(args=[7], queue='celery')
