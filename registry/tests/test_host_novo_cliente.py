"""Escolha do host de um cliente novo (registry/hosts.py::host_para_novo_cliente)."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from registry.hosts import host_para_novo_cliente
from registry.models import Cliente, HostInfraestrutura, Plano, Regiao


class HostParaNovoClienteTests(TestCase):
    def setUp(self):
        for slug in ('anapolis', 'hostinger'):
            Regiao.objects.get_or_create(slug=slug, defaults={'nome': slug})
        self.plano = Plano.objects.create(slug='p-host', nome='P', preco_mensal='10.00')
        self.anapolis = HostInfraestrutura.objects.create(nome='a1', ip='10.0.0.1', regiao_id='anapolis')
        self.hostinger = HostInfraestrutura.objects.create(nome='h1', ip='10.0.0.2', regiao_id='hostinger')
        self.n = 0

    def _cliente(self, host, status='ativo'):
        self.n += 1
        slug = f'c{self.n}'
        return Cliente.objects.create(
            slug=slug, nome=slug, cnpj=f'00.000.000/{self.n:04d}-00', email_contato=f'{slug}@example.invalid',
            subdominio=f'{slug}.ararasuite.com.br', plano=self.plano, status=status, host=host,
        )

    def _marcar(self, *hosts):
        HostInfraestrutura.objects.filter(pk__in=[h.pk for h in hosts]).update(recebe_novos_clientes=True)

    def test_sem_host_marcado_vale_o_primeiro_ativo(self):
        self._cliente(self.anapolis)
        self.assertEqual(host_para_novo_cliente(), self.anapolis)

    def test_sem_host_ativo_devolve_none(self):
        HostInfraestrutura.objects.update(ativo=False)
        self.assertIsNone(host_para_novo_cliente())

    def test_so_hosts_marcados_entram(self):
        self._marcar(self.hostinger)
        self.assertEqual(host_para_novo_cliente(), self.hostinger)

    def test_marcado_com_menos_clientes(self):
        self._marcar(self.anapolis, self.hostinger)
        self._cliente(self.anapolis)
        self.assertEqual(host_para_novo_cliente(), self.hostinger)
        self._cliente(self.hostinger)
        self._cliente(self.hostinger)
        self.assertEqual(host_para_novo_cliente(), self.anapolis)

    def test_cancelados_nao_contam(self):
        self._marcar(self.anapolis, self.hostinger)
        self._cliente(self.anapolis, status='cancelado')
        self._cliente(self.anapolis, status='cancelado')
        self._cliente(self.hostinger)
        self.assertEqual(host_para_novo_cliente(), self.anapolis)

    def test_host_inativo_marcado_nao_entra(self):
        self._marcar(self.anapolis, self.hostinger)
        HostInfraestrutura.objects.filter(pk=self.anapolis.pk).update(ativo=False)
        self._cliente(self.hostinger)
        self.assertEqual(host_para_novo_cliente(), self.hostinger)

    def test_offline_so_se_todos_offline(self):
        self._marcar(self.anapolis, self.hostinger)
        self._cliente(self.hostinger)
        HostInfraestrutura.objects.filter(pk=self.anapolis.pk).update(status_conexao='offline')
        self.assertEqual(host_para_novo_cliente(), self.hostinger)
        HostInfraestrutura.objects.update(status_conexao='offline')
        self.assertEqual(host_para_novo_cliente(), self.anapolis)

    def test_admin_sugere_o_host_no_cliente_novo(self):
        self._marcar(self.hostinger)
        admin = get_user_model().objects.create_superuser('adm-host', 'adm@example.invalid', 'x')
        self.client.force_login(admin)
        resp = self.client.get(reverse('admin:registry_cliente_add'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['adminform'].form.initial.get('host'), self.hostinger.pk)
