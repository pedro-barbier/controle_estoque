"""Proteções da sincronização (controle_estoque-dem.4): versão do programa,
chave de acesso, servidor com banco vazio e reset do estoque em qualquer máquina."""

import json
import os
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from nucleo import storage, sync, sync_config
from tests import util


class _Base(util.TesteComPastas):
    def setUp(self):
        super().setUp()
        self.dados_servidor = self.pasta("servidor")
        util.criar_banco_v6(self.dados_servidor)
        self.porta = util.porta_livre()

    def entrar(self, nome, **kwargs):
        util.usar_pasta(self.pasta(nome), sync_config.PAPEL_SECUNDARIA, self.porta, nome=nome, **kwargs)

    def sincronizar(self):
        return sync.sincronizar("127.0.0.1", self.porta)

    def contar_no_servidor(self, sql):
        conn = sqlite3.connect(os.path.join(self.dados_servidor, "estoque.db"))
        try:
            return conn.execute(sql).fetchone()[0]
        finally:
            conn.close()


class TesteVersao(_Base):
    def test_maquina_em_outra_versao_nao_envia_nada(self):
        with util.servidor_rodando(self.dados_servidor, self.porta):
            self.entrar("caixa")
            self.sincronizar()
            storage.registrar_saida([{"codigo_barras": "111", "nome": "Café A", "quantidade": 1}],
                                    "Loja Y", "05/12/2026", "Ana")
            with mock.patch.object(sync, "PROTOCOLO_VERSAO", 1):
                with self.assertRaises(sync.ErroSincronizacao) as erro:
                    self.sincronizar()
            self.assertIn("versão do programa diferente", str(erro.exception))
            self.assertEqual(self.contar_no_servidor("SELECT COUNT(*) FROM saidas"), 3)

    def test_versao_antiga_sem_cabecalho_e_recusada(self):
        with util.servidor_rodando(self.dados_servidor, self.porta):
            req = Request(f"http://127.0.0.1:{self.porta}/sync/push", data=b"{}", method="POST")
            with self.assertRaises(HTTPError) as erro:
                urlopen(req, timeout=5)
            self.assertEqual(erro.exception.code, 426)
            with erro.exception:
                self.assertIn("Atualize", json.loads(erro.exception.read().decode("utf-8"))["erro"])

    def test_principal_antiga_nao_recebe_o_envio(self):
        recebidos = []

        class PrincipalAntiga(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                recebidos.append(("GET", self.path))
                self.send_response(404)
                self.end_headers()

            def do_POST(self):
                recebidos.append(("POST", self.path))
                self.send_response(200)
                self.end_headers()

        servidor = HTTPServer(("127.0.0.1", 0), PrincipalAntiga)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        try:
            self.entrar("caixa")
            with self.assertRaises(sync.ErroSincronizacao) as erro:
                sync.sincronizar("127.0.0.1", servidor.server_address[1])
        finally:
            servidor.shutdown()
            servidor.server_close()
        self.assertIn("versão antiga", str(erro.exception))
        self.assertEqual(recebidos, [("GET", "/sync/versao")])


class TesteChave(_Base):
    def test_chave_errada_e_recusada_e_dados_locais_ficam(self):
        with util.servidor_rodando(self.dados_servidor, self.porta):
            self.entrar("caixa")
            self.sincronizar()
            storage.adicionar_produto("333", "Café C", "500", "g", False, None)
            self.entrar("caixa", chave="errada")
            with self.assertRaises(sync.ErroSincronizacao) as erro:
                self.sincronizar()
            self.assertIn("Chave de acesso incorreta", str(erro.exception))
            self.assertIsNotNone(storage.buscar_produto("333"))
            self.assertEqual(self.contar_no_servidor("SELECT COUNT(*) FROM produtos"), 2)

    def test_chave_nova_vale_na_hora_sem_reiniciar_o_servidor(self):
        with util.servidor_rodando(self.dados_servidor, self.porta):
            codigo, saida = util.rodar_cli("--dados", self.dados_servidor, "chave", "--nova")
            self.assertEqual(codigo, 0, saida)
            nova = util.rodar_cli("--dados", self.dados_servidor, "chave")[1].strip()
            self.assertIn(nova, saida)
            self.entrar("caixa")
            with self.assertRaises(sync.ErroSincronizacao):
                self.sincronizar()
            self.entrar("caixa", chave=nova)
            self.sincronizar()

    def test_servidor_gera_chave_na_primeira_vez(self):
        pasta = self.pasta("servidor_novo")
        util.criar_banco_v6(pasta)
        with open(os.path.join(pasta, "sync_config.json"), "w", encoding="utf-8") as f:
            json.dump({"papel": "principal"}, f)
        with util.servidor_rodando(pasta, self.porta):
            pass
        chave = util.rodar_cli("--dados", pasta, "chave")[1].strip()
        self.assertRegex(chave, r"^[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}$")


class TesteBancoVazio(_Base):
    def test_servidor_vazio_recusa_e_nao_apaga_a_secundaria(self):
        vazio = self.pasta("servidor_vazio")
        with util.servidor_rodando(vazio, self.porta):
            util.criar_banco_v6(self.pasta("caixa"))
            self.entrar("caixa")
            with self.assertRaises(sync.ErroSincronizacao) as erro:
                self.sincronizar()
            self.assertIn("banco de dados vazio", str(erro.exception))
            self.assertEqual(len(storage.listar_movimentos()), 5)
            codigo, saida = util.rodar_cli("--dados", vazio, "status")
            self.assertIn("banco vazio", saida)

    def test_loja_nova_libera_com_permitir_banco_vazio(self):
        vazio = self.pasta("servidor_vazio")
        with util.servidor_rodando(vazio, self.porta, "--permitir-banco-vazio"):
            self.entrar("caixa")
            storage.adicionar_produto("111", "Café A", "250", "g", False, None)
            self.sincronizar()
            self.assertEqual(self.contar_no_servidor_em(vazio, "SELECT COUNT(*) FROM produtos"), 1)

    def contar_no_servidor_em(self, pasta, sql):
        conn = sqlite3.connect(os.path.join(pasta, "estoque.db"))
        try:
            return conn.execute(sql).fetchone()[0]
        finally:
            conn.close()


class TesteReset(_Base):
    def test_reset_numa_secundaria_chega_ao_servidor_e_as_outras(self):
        with util.servidor_rodando(self.dados_servidor, self.porta):
            self.entrar("caixa2")
            self.sincronizar()
            self.entrar("caixa1")
            self.sincronizar()
            self.assertEqual(storage.resetar_estoque("Pedro"), 5)
            self.assertEqual(storage.listar_movimentos(), [])
            self.sincronizar()
            self.assertEqual(self.contar_no_servidor("SELECT COUNT(*) FROM entradas"), 0)
            self.assertEqual(self.contar_no_servidor("SELECT COUNT(*) FROM saidas"), 0)
            self.assertEqual(self.contar_no_servidor("SELECT COUNT(*) FROM produtos WHERE deletado = 0"), 2)

            # A caixa2 tinha os registros antigos: no sync eles não voltam ao servidor.
            self.entrar("caixa2")
            self.assertEqual(len(storage.listar_movimentos()), 5)
            self.sincronizar()
            self.assertEqual(storage.listar_movimentos(), [])
            self.assertEqual(len(storage.listar_produtos()), 2)
            self.assertEqual(self.contar_no_servidor("SELECT COUNT(*) FROM saidas"), 0)

            # Lançamentos depois do reset seguem normalmente.
            storage.registrar_entrada([{"codigo_barras": "111", "nome": "Café A", "quantidade": 4}],
                                      "Reabastecimento", "", "Ana")
            self.sincronizar()
            self.assertEqual(self.contar_no_servidor("SELECT COUNT(*) FROM entradas"), 1)

    def test_reset_numa_maquina_isolada(self):
        util.usar_pasta(self.dados_servidor)
        self.assertEqual(storage.resetar_estoque("Pedro"), 5)
        self.assertEqual(storage.calcular_quantidades_reais(), [])
        self.assertEqual(len(storage.listar_produtos()), 2)
