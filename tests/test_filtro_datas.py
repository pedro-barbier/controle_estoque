"""Campos de data com barras automáticas e filtro por data de registro ou de
entrega na Visualizar Estoque."""

import queue
import runpy
import tkinter as tk
import unittest
from unittest import mock

from desktop.ui import ui_utils
from nucleo import storage
from tests import util


class TesteMascaraData(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.entry = tk.Entry(self.root)
        self.tecla = ui_utils.habilitar_mascara_data(self.entry)

    def tearDown(self):
        self.root.destroy()

    def digitar(self, texto):
        for char in texto:
            self.tecla(char, char)
        return self.entry.get()

    def apagar(self, keysym="BackSpace", vezes=1):
        for _ in range(vezes):
            self.tecla("", keysym)
        return self.entry.get()

    def test_barras_aparecem_sozinhas(self):
        self.assertEqual(self.digitar("1"), "1")
        self.assertEqual(self.digitar("2"), "12/")
        self.assertEqual(self.digitar("05"), "12/05/")
        self.assertEqual(self.digitar("2026"), "12/05/2026")

    def test_barras_digitadas_sao_ignoradas(self):
        self.assertEqual(self.digitar("12/05/2026"), "12/05/2026")
        self.entry.delete(0, "end")
        self.assertEqual(self.digitar("1-2.0 5a2026"), "12/05/2026")

    def test_no_maximo_oito_numeros(self):
        self.assertEqual(self.digitar("1205202699"), "12/05/2026")

    def test_backspace_passa_por_cima_da_barra(self):
        self.digitar("1205")
        self.assertEqual(self.apagar(), "12/0")
        self.assertEqual(self.apagar(), "12/")
        self.assertEqual(self.apagar(), "1")
        self.assertEqual(self.apagar(vezes=3), "")

    def test_editar_no_meio(self):
        self.digitar("12052026")
        self.entry.icursor(2)  # depois do dia
        self.assertEqual(self.apagar(), "10/52/026")
        self.assertEqual(self.digitar("3"), "13/05/2026")
        self.assertEqual(self.entry.index("insert"), 3, "cursor continua depois da barra")
        self.entry.icursor(0)
        self.assertEqual(self.apagar("Delete"), "30/52/026")

    def test_selecao_e_substituida(self):
        self.digitar("12052026")
        self.entry.selection_range(6, "end")
        self.assertEqual(self.digitar("2027"), "12/05/2027")

    def test_colar_aproveita_so_os_numeros(self):
        # Simula a área de transferência (sem mexer na do usuário).
        with mock.patch.object(self.entry, "clipboard_get", return_value="data: 01-02-2026"):
            self.tecla.colar()
        self.assertEqual(self.entry.get(), "01/02/2026")

    def test_teclas_de_navegacao_e_atalhos_seguem_normais(self):
        for keysym in ("Left", "Right", "Home", "End", "Tab", "Return"):
            self.assertIsNone(self.tecla("", keysym))
        self.assertIsNone(self.tecla("\x03", "c"), "Ctrl+C produz um caractere de controle")
        self.assertEqual(self.tecla("/", "slash"), "break", "/ com AltGr também é ignorada")

    def test_valor_preenchido_pelo_programa_continua_editavel(self):
        self.entry.insert(0, "10/12/2026")
        self.entry.icursor("end")
        self.assertEqual(self.apagar(vezes=4), "10/12/")
        self.assertEqual(self.digitar("2027"), "10/12/2027")


class TesteFiltroPorData(util.TesteComPastas):
    def setUp(self):
        super().setUp()
        util.criar_banco_v6(self.pasta("loja"))
        util.usar_pasta(self.pasta("loja"))
        # Saídas registradas em 01/11; s1 com entrega em 20/11, as outras em 02/11.
        s1 = next(m for m in storage.listar_movimentos() if m["uuid"] == "s1")
        storage.alterar_movimento("saida", "s1", s1["codigo_barras"], s1["nome"], s1["quantidade"],
                                  s1["cliente"], "20/11/2026", admin="Pedro")
        self.app = runpy.run_module("desktop", run_name="desktop_teste")["App"](queue.Queue())
        self.app.withdraw()
        self.app.usuario_logado = "Pedro"
        self.app.show_frame("VisualizarEstoqueFrame")
        self.tela = self.app.frames["VisualizarEstoqueFrame"]

    def tearDown(self):
        self.app.destroy()
        super().tearDown()

    def filtrar(self, campo, inicio="", fim=""):
        self.tela.campo_data_var.set(campo)
        self.tela.data_inicio_var.set(inicio)
        self.tela.data_fim_var.set(fim)
        with mock.patch("desktop.ui.visualizar_estoque.messagebox.showwarning") as aviso:
            self.tela.aplicar_filtros()
        self.assertFalse(aviso.called, aviso.call_args)
        return sorted(self.tela.movimentos_por_item[i]["uuid"] for i in self.tela.tree.get_children())

    def test_por_data_de_registro(self):
        self.assertEqual(self.filtrar("Data de registro", "01/11/2026", "01/11/2026"), ["s0", "s1", "s2"])
        self.assertEqual(self.filtrar("Data de registro", "30/10/2026", "31/10/2026"), ["e0", "e1"])

    def test_por_data_de_entrega(self):
        self.assertEqual(self.filtrar("Data de entrega", "02/11/2026", "02/11/2026"), ["s0", "s2"])
        self.assertEqual(self.filtrar("Data de entrega", "15/11/2026"), ["s1"])
        self.assertEqual(self.filtrar("Data de entrega", "", "05/11/2026"), ["s0", "s2"],
                         "entradas não têm data de entrega")
        self.assertEqual(self.filtrar("Data de entrega", "01/11/2026", "01/11/2026"), [])

    def test_sem_datas_o_seletor_nao_muda_nada(self):
        todos = self.filtrar("Data de registro")
        self.assertEqual(len(todos), 5)
        self.assertEqual(self.filtrar("Data de entrega"), todos)

    def test_trocar_o_seletor_refaz_o_filtro(self):
        self.filtrar("Data de registro", "02/11/2026", "02/11/2026")
        self.assertEqual(self.tela.tree.get_children(), ())
        self.tela.campo_data_var.set("Data de entrega")
        self.tela.campo_data_combo.event_generate("<<ComboboxSelected>>")
        uuids = sorted(self.tela.movimentos_por_item[i]["uuid"] for i in self.tela.tree.get_children())
        self.assertEqual(uuids, ["s0", "s2"])

    def test_limpar_filtros_volta_para_data_de_registro(self):
        self.filtrar("Data de entrega", "02/11/2026")
        self.tela.limpar_filtros()
        self.assertEqual(self.tela.campo_data_var.get(), "Data de registro")
        self.assertEqual(len(self.tela.tree.get_children()), 5)
