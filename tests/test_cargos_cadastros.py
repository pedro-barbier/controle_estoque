"""Cargo de gerenciador e cadastro de produtos/clientes em qualquer máquina
(controle_estoque-dem.3)."""

import os
import queue
import runpy
import shutil
import sqlite3
import time
from unittest import mock

from nucleo import db, storage, sync, sync_config
from tests import util


class TesteMigracaoV8(util.TesteComPastas):
    def test_banco_v6_ganha_cargos_e_clientes_com_uuid_derivado_do_id(self):
        util.criar_banco_v6(self.pasta("loja"))
        util.usar_pasta(self.pasta("loja"))
        conn = db.get_connection()
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION_ATUAL)
        self.assertEqual([r["uuid"] for r in conn.execute("SELECT uuid FROM clientes ORDER BY id")],
                         ["legado-1", "legado-2"])
        self.assertEqual(storage.cargo_do_usuario(next(u for u in storage.listar_usuarios() if u["usuario"] == "Pedro")),
                         storage.CARGO_ADMINISTRADOR)
        self.assertEqual(storage.cargo_do_usuario(next(u for u in storage.listar_usuarios() if u["usuario"] == "Ana")),
                         storage.CARGO_COMUM)
        self.assertEqual(len(storage.listar_produtos()), 2)


class TesteCargos(util.TesteComPastas):
    def setUp(self):
        super().setUp()
        util.criar_banco_v6(self.pasta("loja"))
        util.usar_pasta(self.pasta("loja"))

    def test_permissoes_por_cargo(self):
        storage.criar_usuario("Gil", "x", cargo=storage.CARGO_GERENCIADOR)
        self.assertTrue(storage.usuario_e_gerenciador("gil"))
        self.assertFalse(storage.usuario_e_admin("Gil"))
        self.assertTrue(storage.usuario_e_gerenciador("Pedro"), "administrador também é gerenciador")
        self.assertFalse(storage.usuario_e_gerenciador("Ana"))

        storage.atualizar_usuario("Ana", cargo=storage.CARGO_GERENCIADOR)
        self.assertTrue(storage.usuario_e_gerenciador("Ana"))
        storage.atualizar_usuario("Gil", cargo=storage.CARGO_ADMINISTRADOR)
        self.assertTrue(storage.usuario_e_admin("Gil"))
        storage.atualizar_usuario("Gil", cargo=storage.CARGO_COMUM)
        self.assertFalse(storage.usuario_e_gerenciador("Gil"))

        with self.assertRaises(ValueError):
            storage.atualizar_usuario("Pedro", cargo=storage.CARGO_GERENCIADOR)  # último administrador
        with self.assertRaises(ValueError):
            storage.criar_usuario("Zé", "x", cargo="chefe")

    def test_produto_removido_some_das_listas_e_pode_ser_cadastrado_de_novo(self):
        self.assertTrue(storage.remover_produto("222"))
        self.assertIsNone(storage.buscar_produto("222"))
        self.assertNotIn("222", [p["codigo_barras"] for p in storage.listar_produtos()])
        self.assertFalse(storage.remover_produto("222"))
        storage.adicionar_produto("222", "Café B novo", "250", "g", False, None)
        self.assertEqual(storage.buscar_produto("222")["nome"], "Café B novo")

    def test_cliente_removido_some_da_lista(self):
        clientes = storage.listar_clientes()
        loja_y = next(c for c in clientes if c["nome"] == "Loja Y")
        self.assertTrue(storage.remover_cliente(loja_y["id"]))
        self.assertEqual([c["nome"] for c in storage.listar_clientes()], ["Loja X"])


class TesteCadastroEmSecundarias(util.TesteComPastas):
    def setUp(self):
        super().setUp()
        self.dados_servidor = self.pasta("servidor")
        util.criar_banco_v6(self.dados_servidor)
        self.porta = util.porta_livre()

    def entrar(self, nome):
        util.usar_pasta(self.pasta(nome), sync_config.PAPEL_SECUNDARIA, self.porta, nome=nome)

    def sincronizar(self):
        return sync.sincronizar("127.0.0.1", self.porta)

    def banco_servidor(self):
        conn = sqlite3.connect(os.path.join(self.dados_servidor, "estoque.db"))
        conn.row_factory = sqlite3.Row
        return conn

    def test_cadastros_e_remocoes_de_uma_secundaria_chegam_as_outras(self):
        with util.servidor_rodando(self.dados_servidor, self.porta):
            self.entrar("caixa1")
            self.sincronizar()
            storage.criar_usuario("Gil", "x", cargo=storage.CARGO_GERENCIADOR)
            storage.adicionar_produto("333", "Café C", "500", "g", False, None)
            storage.adicionar_produto("999", "Caixa C", "6", "unidades", True, "6", "333")
            uuid_loja_z = storage.adicionar_cliente("Loja Z", "Norte")
            storage.remover_produto("222")
            storage.remover_cliente("legado-2")
            self.sincronizar()
            # O sync devolve o estado do servidor: os cadastros continuam aqui.
            self.assertIn("333", [p["codigo_barras"] for p in storage.listar_produtos()])
            self.assertIn(uuid_loja_z, [c["id"] for c in storage.listar_clientes()])

            conn = self.banco_servidor()
            self.assertEqual(conn.execute("SELECT deletado FROM produtos WHERE codigo_barras = '222'").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT produto_relacionado FROM produtos WHERE codigo_barras = '999'")
                             .fetchone()[0], "333")
            self.assertEqual(conn.execute("SELECT deletado FROM clientes WHERE uuid = 'legado-2'").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT gerenciador FROM usuarios WHERE usuario = 'Gil'").fetchone()[0], 1)
            conn.close()

            self.entrar("caixa2")
            self.sincronizar()
            self.assertEqual(sorted(p["codigo_barras"] for p in storage.listar_produtos()), ["111", "333", "999"])
            self.assertEqual(sorted(c["nome"] for c in storage.listar_clientes()), ["Loja X", "Loja Z"])
            self.assertTrue(storage.usuario_e_gerenciador("Gil"))
            item = storage.descrever_item_estoque("999")
            self.assertEqual((item["produto_relacionado_codigo"], item["quantidade_pacotes"]), ("333", 6))

            # Recadastrar na caixa2 um produto removido na caixa1 vale a partir daí.
            time.sleep(0.01)
            storage.adicionar_produto("222", "Café B de volta", "250", "g", False, None)
            self.sincronizar()
            self.entrar("caixa1")
            self.sincronizar()
            self.assertEqual(storage.buscar_produto("222")["nome"], "Café B de volta")

    def test_mesmo_cliente_cadastrado_em_duas_maquinas_nao_duplica(self):
        with util.servidor_rodando(self.dados_servidor, self.porta):
            for maquina in ("caixa1", "caixa2"):
                self.entrar(maquina)
                self.sincronizar()
            for maquina in ("caixa1", "caixa2"):
                self.entrar(maquina)
                storage.adicionar_cliente(" loja w ", "")
                self.sincronizar()
            nomes = [c["nome"].strip().lower() for c in storage.listar_clientes()]
            self.assertEqual(nomes.count("loja w"), 1)
            conn = self.banco_servidor()
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM clientes WHERE deletado = 0").fetchone()[0], 3)
            conn.close()

    def test_secundaria_migrada_de_versao_antiga_nao_duplica_clientes(self):
        # Uma caixa com cópia antiga (v6) dos dados da principal, como as da loja hoje.
        os.makedirs(self.pasta("caixa_antiga"))
        shutil.copy(os.path.join(self.dados_servidor, "estoque.db"), self.pasta("caixa_antiga"))
        with util.servidor_rodando(self.dados_servidor, self.porta):
            self.entrar("caixa_antiga")
            self.sincronizar()
            self.assertEqual(sorted(c["nome"] for c in storage.listar_clientes()), ["Loja X", "Loja Y"])
            conn = self.banco_servidor()
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM clientes").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM produtos").fetchone()[0], 2)
            conn.close()


class TesteMenuPorCargo(util.TesteComPastas):
    def setUp(self):
        super().setUp()
        util.criar_banco_v6(self.pasta("loja"))
        util.usar_pasta(self.pasta("loja"), sync_config.PAPEL_SECUNDARIA)
        storage.criar_usuario("Gil", "x", cargo=storage.CARGO_GERENCIADOR)
        modulo = runpy.run_module("desktop", run_name="desktop_teste")
        self.app = modulo["App"](queue.Queue())
        self.app.withdraw()
        self.menu = self.app.frames["MainMenu"]

    def tearDown(self):
        self.app.destroy()
        super().tearDown()

    def botoes_visiveis(self):
        self.menu.on_show()
        self.app.update_idletasks()
        visiveis = [b.cget("text") for b, _ in self.menu.botoes_menu if b.winfo_manager()]
        for botao in (self.menu.usuarios_button, self.menu.reset_button):
            if botao.winfo_manager():
                visiveis.append(botao.cget("text"))
        return visiveis

    def test_botoes_de_cadastro_so_para_gerenciador_e_administrador(self):
        cadastro = {"Registrar Produto", "Remover Produto", "Gerenciar Clientes"}
        self.app.usuario_logado = None
        self.assertFalse(cadastro & set(self.botoes_visiveis()))
        self.app.usuario_logado = "Ana"
        visiveis = self.botoes_visiveis()
        self.assertFalse(cadastro & set(visiveis))
        self.assertIn("Registrar para Estoque", visiveis)
        self.assertIn("Remover do Estoque", visiveis)
        self.app.usuario_logado = "Gil"
        visiveis = self.botoes_visiveis()
        self.assertTrue(cadastro <= set(visiveis), "gerenciador vê os cadastros, inclusive numa secundária")
        self.assertNotIn("Usuários", visiveis)
        self.app.usuario_logado = "Pedro"
        visiveis = self.botoes_visiveis()
        self.assertTrue(cadastro <= set(visiveis))
        self.assertIn("Usuários", visiveis)

    def test_usuario_comum_nao_abre_tela_de_cadastro(self):
        self.app.usuario_logado = "Ana"
        with mock.patch("tkinter.messagebox.showerror") as erro:
            self.app.show_frame("ClientesFrame")
        self.assertTrue(erro.called)
        self.assertNotEqual(self.app.current_frame_name, "ClientesFrame")
        self.app.usuario_logado = "Gil"
        self.app.show_frame("ClientesFrame")
        self.assertEqual(self.app.current_frame_name, "ClientesFrame")
