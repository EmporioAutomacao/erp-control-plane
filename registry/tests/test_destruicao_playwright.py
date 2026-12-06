"""Telas da destruição de cliente no navegador: confirmação com senha, acompanhamento, cancelar e arquivo."""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from registry.models import BackupCliente, Cliente, DestruicaoCliente, Plano
from registry.tests.playwright_base import PlaywrightAdminTestCase

SENHA = 'SenhaSegura123!'


class DestruicaoPlaywrightTests(PlaywrightAdminTestCase):
    def setUp(self):
        cache.clear()
        alvos = {
            'tag': ('registry.versoes.tag_em_execucao', {'return_value': ''}),
            'configurado': ('registry.storage_backup.configurado', {'return_value': True}),
            'iniciar': ('registry.tasks.task_destruicao_iniciar.delay', {}),
            'religar': ('registry.tasks._religar_app', {}),
            'url': ('registry.storage_backup.url_download', {'return_value': 'http://fake-bucket/arquivo.tar.gz'}),
        }
        self.p = {}
        for nome, (alvo, kw) in alvos.items():
            self.p[nome] = patch(alvo, **kw).start()
        self.addCleanup(patch.stopall)
        self.user = get_user_model().objects.create_superuser('admin_dst_pw', 'dst@example.com', SENHA)
        plano = Plano.objects.create(slug='basico-dst-pw', nome='Basico', preco_mensal='0.00')
        self.cliente = Cliente.objects.create(
            slug='pw-dst', nome='Cliente Destruir', cnpj='11.222.333/0001-77', email_contato='d@example.com',
            subdominio='pw-dst.ararasuite.com.br', plano=plano, status='ativo', versao_erp='0.0.148',
            data_ativacao=timezone.localdate(),
        )
        self.dialogos = []

    def _ir(self, nome, *args):
        self.page.goto(self.live_server_url + reverse(nome, args=args))
        self.page.wait_for_load_state('load')

    def _aba_status(self, alvo):
        """Abre a aba Status e Ações. O JS das abas restaura a última aba lembrada logo depois do load,
        e um clique cedo demais é desfeito; repete até `alvo` (um locator da aba) ficar visível."""
        aba = self.page.locator('[x-data*="activeFieldsetTab"] nav a', has_text='Status e Ações').first
        for _ in range(10):
            aba.click()
            try:
                alvo.wait_for(state='visible', timeout=1500)
                return
            except Exception:
                continue
        alvo.wait_for(state='visible')

    def _aceitar_dialogos(self):
        def responder(dialogo):
            self.dialogos.append(dialogo.message)
            dialogo.accept()
        self.page.on('dialog', responder)
        self.addCleanup(self.page.remove_listener, 'dialog', responder)

    def _preencher(self, senha, slug='pw-dst', motivo='Contrato encerrado'):
        self.page.locator('#motivo').fill(motivo)
        self.page.locator('#confirmacao').fill(slug)
        self.page.locator('#senha').fill(senha)
        self.page.get_by_role('button', name='Fazer o backup final e destruir').click()
        self.page.wait_for_load_state('load')

    def test_botao_abre_a_confirmacao_e_senha_errada_nao_faz_nada(self):
        self.autenticar_admin(self.user)
        self._ir('admin:registry_cliente_change', self.cliente.pk)
        destruir = self.page.get_by_role('link', name='Destruir…')
        self._aba_status(destruir)
        destruir.click()
        self.page.wait_for_load_state('load')
        self.page.get_by_text('Isto não tem volta.').wait_for()
        self.assertIn('90 dias', self.page.content())

        self._preencher('senha-errada')
        self.page.get_by_text('Senha incorreta.').wait_for()
        self.assertEqual(self.page.locator('#motivo').input_value(), 'Contrato encerrado')  # não perde o motivo
        self.assertFalse(DestruicaoCliente.objects.exists())
        self.p['iniciar'].assert_not_called()

    def test_pedido_valido_acompanha_e_cancela(self):
        self._aceitar_dialogos()
        self.autenticar_admin(self.user)
        self._ir('admin:registry_cliente_destruir', self.cliente.pk)
        self._preencher(SENHA)

        d = DestruicaoCliente.objects.get()
        self.assertIn(reverse('admin:registry_destruicaocliente_change', args=[d.pk]), self.page.url)
        self.page.get_by_text('backup final em andamento').first.wait_for()
        self.page.get_by_text('Destruição pedida por admin_dst_pw').first.wait_for()
        self.p['iniciar'].assert_called_once_with(d.pk)

        # cadastro do cliente fica somente leitura, com o aviso
        self._ir('admin:registry_cliente_change', self.cliente.pk)
        self._aba_status(self.page.get_by_text('Destruição em andamento').first)
        self.assertEqual(self.page.locator('#id_status').count(), 0)

        # cancelar religa e mantém o cliente
        DestruicaoCliente.objects.filter(pk=d.pk).update(replicas_app={'web': 1, 'cron': 1})
        self._ir('admin:registry_destruicaocliente_change', d.pk)
        self.page.get_by_role('button', name='⏹ Cancelar a destruição').click()
        self.page.get_by_text('cancelada: o ERP foi religado').first.wait_for()
        self.assertIn('Cancelar a destruição?', self.dialogos[0])
        d.refresh_from_db()
        self.assertEqual(d.status, 'cancelada')
        self.p['religar'].assert_called_once_with('pw-dst', {'web': 1, 'cron': 1})
        self.assertTrue(Cliente.objects.filter(pk=self.cliente.pk).exists())

    def test_arquivo_concluido_baixa_e_so_apaga_depois_do_prazo(self):
        d = DestruicaoCliente.objects.create(
            cliente=None, cliente_uuid=self.cliente.pk, slug='antigo', nome='Cliente Antigo', motivo='Teste',
            solicitada_por_nome='admin_dst_pw', status='concluida', concluida_em=timezone.now(),
            arquivado_ate=timezone.localdate() + timedelta(days=90),
            arquivo_path='s3://arquivados/antigo/x/backup.tar.gz', sha256='a' * 64, tamanho_bytes=4096,
        )
        self.autenticar_admin(self.user)
        self._ir('admin:registry_destruicaocliente_changelist')
        self.page.get_by_text('Concluída (backup arquivado)').first.wait_for()

        self._ir('admin:registry_destruicaocliente_change', d.pk)
        self.page.get_by_text('não pode ser apagado antes disso').wait_for()
        url_excluir = reverse('admin:registry_destruicaocliente_delete', args=[d.pk])
        self.assertEqual(self.page.locator(f'a[href="{url_excluir}"]').count(), 0)
        with self.page.expect_request('http://fake-bucket/arquivo.tar.gz'):
            self.page.route('http://fake-bucket/**', lambda rota: rota.fulfill(status=200, body='ok'))
            self.page.get_by_role('link', name='⬇ Baixar').click()

        DestruicaoCliente.objects.filter(pk=d.pk).update(arquivado_ate=timezone.localdate() - timedelta(days=1))
        with patch('registry.storage_backup.apagar') as apagar:
            self._ir('admin:registry_destruicaocliente_change', d.pk)
            self.page.get_by_text('pode ser apagado (superusuário)').wait_for()
            self.page.locator(f'a[href="{url_excluir}"]').first.click()  # depois do prazo o link aparece
            self.page.wait_for_load_state('load')
            self.page.get_by_role('button', name='Sim, eu tenho certeza').click()
            self.page.wait_for_load_state('load')
        apagar.assert_called_once_with('s3://arquivados/antigo/x/backup.tar.gz')
        self.assertFalse(DestruicaoCliente.objects.exists())

    def test_staff_sem_permissao_nao_chega_na_tela(self):
        staff = get_user_model().objects.create_user('op_dst_pw', 'op@example.com', SENHA, is_staff=True)
        from django.contrib.auth.models import Permission
        staff.user_permissions.add(*Permission.objects.filter(codename__in=['view_cliente', 'change_cliente']))
        self.autenticar_admin(staff)
        self._ir('admin:registry_cliente_destruir', self.cliente.pk)
        self.page.get_by_text('Você não tem permissão para destruir clientes.').first.wait_for()
        self.assertEqual(self.page.locator('#senha').count(), 0)
        self.assertFalse(BackupCliente.objects.exists())
