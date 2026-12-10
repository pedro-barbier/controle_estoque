"""Alteração de clientes e a tela única de produtos (cadastrar, alterar e
remover pelo código de barras), propagadas a todas as máquinas."""

import os
import queue
import runpy
import sqlite3
from unittest import mock

from desktop.ui import produtos as tela_produtos
from nucleo import storage, sync, sync_config
from tests import util


class TesteAlteracaoNoNucleo(util.TesteComPastas):
    def setUp(self):
        super().setUp()
        util.criar_banco_v6(self.pasta("loja"))
        util.usar_pasta(self.pasta("loja"))

    def cliente(self, nome):
        return next(c for c in storage.listar_clientes() if c["nome"] == nome)

    def test_alterar_cliente(self):
        loja_y = self.cliente("Loja Y")
        self.assertTrue(storage.alterar_cliente(loja_y["id"], "  Loja Y Nova ", " Sul "))
        alterado = next(c for c in storage.listar_clientes() if c["id"] == loja_y["id"])
        self.assertEqual((alterado["nome"], alterado["unidade"]), ("Loja Y Nova", "Sul"))

    def test_alterar_cliente_recusa_duplicado_e_nome_vazio(self):
        loja_y = self.cliente("Loja Y")
        with self.assertRaises(ValueError):
            storage.alterar_cliente(loja_y["id"], "loja x", "centro")  # igual à Loja X - Centro
        with self.assertRaises(ValueError):
            storage.alterar_cliente(loja_y["id"], "  ", "")
        self.assertTrue(storage.alterar_cliente(loja_y["id"], "Loja Y", "Centro"), "só a unidade igual não é duplicado")

    def test_alterar_cliente_removido(self):
        loja_y = self.cliente("Loja Y")
        storage.remover_cliente(loja_y["id"])
        self.assertFalse(storage.alterar_cliente(loja_y["id"], "Loja Y", ""))

    def test_alterar_produto(self):
        self.assertTrue(storage.alterar_produto("111", "Café A Premium", "500", "g", False, None))
        produto = storage.buscar_produto("111")
        self.assertEqual((produto["nome"], float(produto["valor"])), ("Café A Premium", 500.0))
        self.assertFalse(storage.alterar_produto("nao-existe", "X", "1", "g", False, None))

    def test_produto_relacionado_de_caixa_nao_pode_ser_removido_nem_virar_caixa(self):
        storage.adicionar_produto("999", "Caixa Café A", "6", "unidades", True, "6", "111")
        with self.assertRaises(ValueError) as erro:
            storage.remover_produto("111")
        self.assertIn("Caixa Café A (999)", str(erro.exception))
        self.assertIsNotNone(storage.buscar_produto("111"))
        with self.assertRaises(ValueError):
            storage.alterar_produto("111", "Café A", "250", "g", True, "6", "222")
        with self.assertRaises(ValueError):
            storage.alterar_produto("999", "Caixa", "6", "unidades", True, "6", "999")
        # Sem a caixa, o produto pode ser removido.
        self.assertTrue(storage.remover_produto("999"))
        self.assertTrue(storage.remover_produto("111"))


class TesteAlteracoesEntreMaquinas(util.TesteComPastas):
    def test_alteracoes_e_remocoes_chegam_as_outras_maquinas(self):
        dados_servidor = self.pasta("servidor")
        util.criar_banco_v6(dados_servidor)
        porta = util.porta_livre()

        def entrar(nome):
            util.usar_pasta(self.pasta(nome), sync_config.PAPEL_SECUNDARIA, porta, nome=nome)

        with util.servidor_rodando(dados_servidor, porta):
            entrar("caixa2")
            sync.sincronizar("127.0.0.1", porta)
            entrar("caixa1")
            sync.sincronizar("127.0.0.1", porta)
            loja_y = next(c for c in storage.listar_clientes() if c["nome"] == "Loja Y")
            storage.alterar_cliente(loja_y["id"], "Loja Y Renomeada", "Sul")
            storage.alterar_produto("111", "Café A Premium", "500", "g", False, None)
            sync.sincronizar("127.0.0.1", porta)

            conn = sqlite3.connect(os.path.join(dados_servidor, "estoque.db"))
            self.assertEqual(conn.execute("SELECT nome, unidade FROM clientes WHERE uuid = ?", (loja_y["id"],))
                             .fetchone(), ("Loja Y Renomeada", "Sul"))
            self.assertEqual(conn.execute("SELECT nome FROM produtos WHERE codigo_barras = '111'").fetchone()[0],
                             "Café A Premium")
            conn.close()

            entrar("caixa2")
            sync.sincronizar("127.0.0.1", porta)
            self.assertIn("Loja Y Renomeada", [c["nome"] for c in storage.listar_clientes()])
            self.assertEqual(storage.buscar_produto("111")["nome"], "Café A Premium")
            storage.remover_produto("222")
            sync.sincronizar("127.0.0.1", porta)

            entrar("caixa1")
            sync.sincronizar("127.0.0.1", porta)
            self.assertIsNone(storage.buscar_produto("222"))


class _TesteComApp(util.TesteComPastas):
    def setUp(self):
        super().setUp()
        util.criar_banco_v6(self.pasta("loja"))
        util.usar_pasta(self.pasta("loja"))
        self.sync = mock.patch("nucleo.sync.sincronizar_em_segundo_plano")
        self.envio = self.sync.start()
        self.app = runpy.run_module("desktop", run_name="desktop_teste")["App"](queue.Queue())
        self.app.withdraw()
        self.app.usuario_logado = "Pedro"

    def tearDown(self):
        self.app.destroy()
        self.sync.stop()
        super().tearDown()


class TesteTelaClientes(_TesteComApp):
    def setUp(self):
        super().setUp()
        self.app.show_frame("ClientesFrame")
        self.tela = self.app.frames["ClientesFrame"]

    def selecionar(self, nome):
        iid = next(c["id"] for c in storage.listar_clientes() if c["nome"] == nome)
        self.tela.tree.selection_set(iid)
        self.tela.on_select()
        return iid

    def test_selecionar_preenche_e_alterar_salva(self):
        self.assertEqual(str(self.tela.alterar_button.cget("state")), "disabled")
        iid = self.selecionar("Loja X")
        self.assertEqual((self.tela.nome_var.get(), self.tela.unidade_var.get()), ("Loja X", "Centro"))
        self.assertEqual(str(self.tela.alterar_button.cget("state")), "normal")
        self.tela.nome_var.set("Loja X Matriz")
        with mock.patch("desktop.ui.clientes.messagebox.askyesno", return_value=True):
            self.tela.on_enter()  # Enter com um cliente selecionado altera, não cadastra
        cliente = next(c for c in storage.listar_clientes() if c["id"] == iid)
        self.assertEqual((cliente["nome"], cliente["unidade"]), ("Loja X Matriz", "Centro"))
        self.assertEqual(len(storage.listar_clientes()), 2)
        self.assertTrue(self.envio.called, "a alteração é enviada às outras máquinas")
        self.assertEqual(self.tela.nome_var.get(), "", "o formulário volta ao modo de cadastro")
        self.assertIsNone(self.tela.cliente_em_edicao)

    def test_alteracao_duplicada_e_recusada(self):
        self.selecionar("Loja Y")
        self.tela.nome_var.set("Loja X")
        self.tela.unidade_var.set("Centro")
        with mock.patch("desktop.ui.clientes.messagebox.askyesno", return_value=True):
            self.tela.on_alterar()
        self.assertIn("Já existe", self.tela.status_label.cget("text"))
        self.assertFalse(self.envio.called)

    def test_limpar_volta_a_cadastrar(self):
        self.selecionar("Loja Y")
        self.tela.limpar_formulario()
        self.tela.nome_var.set("Loja Z")
        self.tela.on_enter()
        self.assertIn("Loja Z", [c["nome"] for c in storage.listar_clientes()])
        self.assertIn("Loja Y", [c["nome"] for c in storage.listar_clientes()])


class TesteTelaProdutos(_TesteComApp):
    def setUp(self):
        super().setUp()
        self.app.show_frame("ProdutosFrame")
        self.tela = self.app.frames["ProdutosFrame"]

    def buscar(self, codigo):
        self.tela.barcode_var.set(codigo)
        self.tela.on_barcode_submit()

    def salvar(self):
        with mock.patch("desktop.ui.produtos.messagebox") as caixa:
            self.tela.on_save()
        return caixa

    def test_codigo_existente_abre_os_dados_para_alterar(self):
        self.buscar("111")
        self.assertEqual(self.tela.modo, tela_produtos.MODO_ALTERACAO)
        self.assertEqual(self.tela.nome_var.get(), storage.buscar_produto("111")["nome"])
        self.assertEqual(str(self.tela.barcode_entry.cget("state")), "disabled")
        self.assertTrue(self.tela.remover_button.winfo_manager(), "botão Remover aparece")
        self.assertEqual(self.tela.salvar_button.cget("text"), "Salvar Alterações")
        self.tela.nome_var.set("Café A Gourmet")
        self.tela.valor_var.set("1")
        self.tela.unidade_var.set("kg")
        caixa = self.salvar()
        self.assertFalse(caixa.showwarning.called or caixa.showerror.called)
        produto = storage.buscar_produto("111")
        self.assertEqual((produto["nome"], float(produto["valor"]), produto["unidade_medida"]),
                         ("Café A Gourmet", 1.0, "kg"))
        self.assertTrue(self.envio.called)
        self.assertIsNone(self.tela.modo, "volta para a leitura de código")
        self.assertEqual(str(self.tela.barcode_entry.cget("state")), "normal")

    def test_codigo_novo_abre_em_branco_para_cadastrar(self):
        self.buscar("444")
        self.assertEqual(self.tela.modo, tela_produtos.MODO_CADASTRO)
        self.assertEqual(self.tela.nome_var.get(), "")
        self.assertFalse(self.tela.remover_button.winfo_manager(), "sem Remover no cadastro")
        self.assertEqual(self.tela.salvar_button.cget("text"), "Cadastrar Produto")
        self.tela.nome_var.set("Chá Verde")
        self.tela.valor_var.set("100")
        self.salvar()
        self.assertEqual(storage.buscar_produto("444")["nome"], "Chá Verde")
        self.assertTrue(self.envio.called)

    def test_caixa_existente_abre_com_quantidade_e_relacionado(self):
        storage.adicionar_produto("999", "Caixa Café A (6 un.)", "1500", "g", True, "6", "111")
        self.buscar("999")
        self.assertEqual(self.tela.caixa_var.get(), "sim")
        self.assertEqual(self.tela.qtd_var.get(), "6")
        self.assertEqual(self.tela.relacionado_map.get(self.tela.relacionado_var.get()), "111")
        self.assertNotIn("999", self.tela.relacionado_map.values(), "a caixa não aparece como relacionado de si")
        self.tela.qtd_var.set("12")
        self.assertEqual(self.tela.nome_var.get(), "Caixa Café A (6 un.)",
                         "na alteração o nome não é sobrescrito automaticamente")
        self.salvar()
        self.assertEqual(storage.buscar_produto("999")["quantidade_pacotes"], "12")

    def test_remover(self):
        self.buscar("222")
        with mock.patch("desktop.ui.produtos.messagebox") as caixa:
            caixa.askyesno.return_value = True
            self.tela.on_remover()
        self.assertIsNone(storage.buscar_produto("222"))
        self.assertTrue(self.envio.called)

    def test_remover_produto_de_caixa_e_recusado(self):
        storage.adicionar_produto("999", "Caixa Café A", "6", "unidades", True, "6", "111")
        self.buscar("111")
        with mock.patch("desktop.ui.produtos.messagebox") as caixa:
            caixa.askyesno.return_value = True
            self.tela.on_remover()
        self.assertTrue(caixa.showerror.called)
        self.assertIsNotNone(storage.buscar_produto("111"))
        self.assertEqual(self.tela.modo, tela_produtos.MODO_ALTERACAO, "continua na tela do produto")

    def test_cancelar_libera_o_codigo(self):
        self.buscar("111")
        self.tela.on_cancel()
        self.assertIsNone(self.tela.modo)
        self.assertEqual(self.tela.barcode_var.get(), "")
        self.assertEqual(str(self.tela.barcode_entry.cget("state")), "normal")


def _registros(pasta, sql, parametros=()):
    conn = sqlite3.connect(os.path.join(pasta, "estoque.db"))
    try:
        return conn.execute(sql, parametros).fetchall()
    finally:
        conn.close()


class TesteRenomearAtualizaRegistros(util.TesteComPastas):
    """Renomear cliente/produto renomeia os registros já lançados com ele."""

    def setUp(self):
        super().setUp()
        util.criar_banco_v6(self.pasta("loja"))
        util.usar_pasta(self.pasta("loja"))

    def clientes_dos_registros(self):
        return sorted(m["cliente"] for m in storage.listar_movimentos() if m["cliente"])

    def test_renomear_cliente(self):
        loja_x = next(c for c in storage.listar_clientes() if c["nome"] == "Loja X")
        self.assertEqual(storage.contar_registros_do_cliente("Loja X - Centro"), 3)
        storage.alterar_cliente(loja_x["id"], "Loja X Matriz", "Centro")
        self.assertEqual(self.clientes_dos_registros(), ["Loja X Matriz - Centro"] * 3 + ["Loja Y"])
        alterados = _registros(self.pasta("loja"), "SELECT alterado_por FROM saidas WHERE alterado_por != ''")
        self.assertEqual(alterados, [], "não aparece como alteração de administrador")

    def test_mudar_so_a_unidade_tambem_renomeia(self):
        loja_y = next(c for c in storage.listar_clientes() if c["nome"] == "Loja Y")
        storage.alterar_cliente(loja_y["id"], "Loja Y", "Sul")
        self.assertIn("Loja Y - Sul", self.clientes_dos_registros())
        self.assertNotIn("Loja Y", self.clientes_dos_registros())

    def test_renomear_produto_so_mexe_nos_registros_com_o_nome_antigo(self):
        # Um registro antigo de outro produto com o mesmo código (código reaproveitado).
        storage.registrar_entrada([{"codigo_barras": "111", "nome": "TESTE", "quantidade": 1}],
                                  "Reabastecimento", "", "Pedro")
        nome_antigo = storage.buscar_produto("111")["nome"]
        antes = storage.contar_registros_do_produto("111", nome_antigo)
        self.assertGreater(antes, 0)
        storage.alterar_produto("111", "Café A Premium", "250", "g", False, None)
        nomes = [m["nome"] for m in storage.listar_movimentos() if m["codigo_barras"] == "111"]
        self.assertEqual(nomes.count("Café A Premium"), antes)
        self.assertEqual(nomes.count("TESTE"), 1)
        self.assertNotIn(nome_antigo, nomes)

    def test_codigo_reaproveitado_depois_de_removido_nao_renomeia(self):
        nome_antigo = storage.buscar_produto("222")["nome"]
        storage.remover_produto("222")
        storage.adicionar_produto("222", "Outro Produto", "1", "kg", False, None)
        nomes = {m["nome"] for m in storage.listar_movimentos() if m["codigo_barras"] == "222"}
        self.assertEqual(nomes, {nome_antigo})


class TesteRenomearEntreMaquinas(util.TesteComPastas):
    def test_registros_de_todas_as_maquinas_sao_renomeados(self):
        dados_servidor = self.pasta("servidor")
        util.criar_banco_v6(dados_servidor)
        porta = util.porta_livre()

        def entrar(nome):
            util.usar_pasta(self.pasta(nome), sync_config.PAPEL_SECUNDARIA, porta, nome=nome)

        def sincronizar():
            sync.sincronizar("127.0.0.1", porta)

        with util.servidor_rodando(dados_servidor, porta):
            entrar("caixa1")
            sincronizar()
            # A caixa2 lança uma saída que a caixa1 ainda não conhece...
            entrar("caixa2")
            sincronizar()
            storage.registrar_saida([{"codigo_barras": "111", "nome": "Café A", "quantidade": 2}],
                                    "Loja X - Centro", "10/12/2026", "Ana")
            sincronizar()
            # ...e a caixa1 renomeia o cliente e o produto sem ter sincronizado de novo.
            entrar("caixa1")
            loja_x = next(c for c in storage.listar_clientes() if c["nome"] == "Loja X")
            storage.alterar_cliente(loja_x["id"], "Loja X Matriz", "Centro")
            storage.alterar_produto("111", "Café A Premium", "250", "g", False, None)
            sincronizar()

            self.assertEqual(
                _registros(dados_servidor, "SELECT COUNT(*) FROM saidas WHERE cliente = 'Loja X - Centro'")[0][0], 0)
            self.assertEqual(
                _registros(dados_servidor, "SELECT COUNT(*) FROM saidas WHERE cliente = 'Loja X Matriz - Centro'")[0][0],
                4, "inclusive a saída que só a principal tinha")
            self.assertEqual(
                _registros(dados_servidor, "SELECT COUNT(*) FROM saidas WHERE codigo_barras = '111' AND nome = 'Café A'")
                [0][0], 0)

            for maquina in ("caixa1", "caixa2"):
                entrar(maquina)
                sincronizar()
                clientes = {m["cliente"] for m in storage.listar_movimentos() if m["tipo"] == "saida"}
                self.assertEqual(clientes, {"Loja X Matriz - Centro"}, maquina)
                nomes = {m["nome"] for m in storage.listar_movimentos() if m["codigo_barras"] == "111"}
                self.assertEqual(nomes, {"Café A Premium"}, maquina)
            self.assertEqual(
                _registros(dados_servidor, "SELECT COUNT(*) FROM saidas WHERE alterado_por != ''")[0][0], 0)
