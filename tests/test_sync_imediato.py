"""Dados mais atualizados entre as máquinas (controle_estoque-dem.5): envio
logo após cada gravação e busca ao abrir Visualizar Estoque."""

import os
import queue
import runpy
import sqlite3
import threading
import time
from unittest import mock

from nucleo import storage, sync, sync_config
from tests import util


def esperar(condicao, segundos=10, app=None):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if app is not None:
            app.update()
        if condicao():
            return True
        time.sleep(0.05)
    return False


class TesteEnvioImediato(util.TesteComPastas):
    def setUp(self):
        super().setUp()
        self.dados_servidor = self.pasta("servidor")
        util.criar_banco_v6(self.dados_servidor)
        self.porta = util.porta_livre()

    def saidas_no_servidor(self):
        conn = sqlite3.connect(os.path.join(self.dados_servidor, "estoque.db"))
        try:
            return conn.execute("SELECT COUNT(*) FROM saidas").fetchone()[0]
        finally:
            conn.close()

    def test_gravacoes_seguidas_chegam_ao_servidor_agrupadas(self):
        with util.servidor_rodando(self.dados_servidor, self.porta):
            util.usar_pasta(self.pasta("caixa"), sync_config.PAPEL_SECUNDARIA, self.porta)
            sync.sincronizar("127.0.0.1", self.porta)
            original = sync.sincronizar_conforme_config
            rodadas = []
            primeira_comecou, liberar_primeira = threading.Event(), threading.Event()

            def contar():
                rodadas.append(1)
                if len(rodadas) == 1:
                    # Segura a primeira rodada para as gravações seguintes
                    # acontecerem com uma sincronização em andamento.
                    primeira_comecou.set()
                    liberar_primeira.wait(10)
                original()

            def gravar():
                storage.registrar_saida([{"codigo_barras": "111", "nome": "Café A", "quantidade": 1}],
                                        "Loja Y", "05/12/2026", "Ana")
                sync.sincronizar_em_segundo_plano()

            with mock.patch.object(sync, "sincronizar_conforme_config", contar):
                gravar()
                self.assertTrue(primeira_comecou.wait(10))
                for _ in range(4):
                    gravar()
                liberar_primeira.set()
                self.assertTrue(esperar(lambda: self.saidas_no_servidor() == 8), "as 5 saídas chegam ao servidor")
                self.assertTrue(esperar(lambda: not sync._sync_em_andamento.locked()))
            self.assertEqual(len(rodadas), 2, "os 4 pedidos feitos durante a 1ª rodada viram uma rodada só")
            self.assertEqual(storage.movimentos_pendentes()["saidas"], [])


class TesteVisualizarBuscaAoAbrir(util.TesteComPastas):
    def test_lista_recarrega_com_registros_de_outra_maquina(self):
        dados_servidor = self.pasta("servidor")
        util.criar_banco_v6(dados_servidor)
        porta = util.porta_livre()
        with util.servidor_rodando(dados_servidor, porta):
            util.usar_pasta(self.pasta("caixa1"), sync_config.PAPEL_SECUNDARIA, porta, nome="caixa1")
            sync.sincronizar("127.0.0.1", porta)
            util.usar_pasta(self.pasta("caixa2"), sync_config.PAPEL_SECUNDARIA, porta, nome="caixa2")
            sync.sincronizar("127.0.0.1", porta)
            storage.registrar_saida([{"codigo_barras": "222", "nome": "Café B", "quantidade": 3}],
                                    "Loja X - Centro", "06/12/2026", "Ana")
            sync.sincronizar("127.0.0.1", porta)

            util.usar_pasta(self.pasta("caixa1"), sync_config.PAPEL_SECUNDARIA, porta, nome="caixa1")
            app = runpy.run_module("desktop", run_name="desktop_teste")["App"](queue.Queue())
            try:
                app.withdraw()
                app.usuario_logado = "Ana"
                tela = app.frames["VisualizarEstoqueFrame"]
                app.show_frame("VisualizarEstoqueFrame")
                self.assertEqual(len(tela.tree.get_children()), 5, "antes: só o que a caixa1 tinha")
                self.assertTrue(esperar(lambda: "Atualizado" in tela.atualizacao_label.cget("text"), app=app),
                                tela.atualizacao_label.cget("text"))
                self.assertEqual(len(tela.tree.get_children()), 6)
            finally:
                app.destroy()

    def test_sem_contato_com_a_principal_avisa_e_mostra_os_dados_locais(self):
        util.criar_banco_v6(self.pasta("caixa"))
        util.usar_pasta(self.pasta("caixa"), sync_config.PAPEL_SECUNDARIA, util.porta_livre())
        app = runpy.run_module("desktop", run_name="desktop_teste")["App"](queue.Queue())
        try:
            app.withdraw()
            app.usuario_logado = "Ana"
            tela = app.frames["VisualizarEstoqueFrame"]
            app.show_frame("VisualizarEstoqueFrame")
            self.assertTrue(esperar(lambda: "sem contato" in tela.atualizacao_label.cget("text"), app=app),
                            tela.atualizacao_label.cget("text"))
            self.assertEqual(len(tela.tree.get_children()), 5)
        finally:
            app.destroy()
