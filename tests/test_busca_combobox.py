"""Busca ao digitar nas listas de produto/cliente (desktop/ui/ui_utils.py)."""

import time
import tkinter as tk
import unittest
from tkinter import ttk

from desktop.ui import ui_utils

VALORES = [
    "todos",
    "Café Arábica (111)",
    "Café Bourbon (222)",
    "Caixa Chá Matte Frutas Vermelhas (C5)",
    "Chá Verde (333)",
    "Loja X - Centro",
    "Loja Y",
]


class TesteBuscaAoDigitar(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.combo = ttk.Combobox(self.root, values=VALORES, state="readonly")
        self.combo.current(0)
        self.agora = 0.0
        self.tecla = ui_utils.habilitar_busca_por_letra(self.combo, relogio=lambda: self.agora)
        self.avisos = []
        self.combo.bind("<<ComboboxSelected>>", lambda e: self.avisos.append(self.combo.get()))

    def tearDown(self):
        self.root.destroy()

    def digitar(self, texto, intervalo=0.2):
        for char in texto:
            self.agora += intervalo
            self.tecla(char, char)
        return self.combo.get()

    def test_letras_em_sequencia_formam_o_texto_da_busca(self):
        self.assertEqual(self.digitar("caf"), "Café Arábica (111)")
        self.assertEqual(self.digitar("e b"), "Café Bourbon (222)")

    def test_ignora_acentos_e_maiusculas(self):
        self.assertEqual(self.digitar("CHA V"), "Chá Verde (333)")

    def test_parte_do_nome_quando_nenhum_comeca_com_o_texto(self):
        self.assertEqual(self.digitar("frutas"), "Caixa Chá Matte Frutas Vermelhas (C5)")
        self.agora += 5
        self.assertEqual(self.digitar("centro"), "Loja X - Centro")

    def test_pausa_comeca_uma_busca_nova(self):
        self.digitar("caf")
        self.agora += ui_utils.TEMPO_LIMITE_BUSCA + 0.1
        self.assertEqual(self.digitar("lo"), "Loja X - Centro")

    def test_backspace_apaga_a_ultima_letra(self):
        self.assertEqual(self.digitar("caix"), "Caixa Chá Matte Frutas Vermelhas (C5)")
        for _ in range(2):
            self.agora += 0.2
            self.tecla("", "BackSpace")
        self.assertEqual(self.combo.get(), "Café Arábica (111)", "buffer voltou a ser 'ca'")
        self.assertEqual(self.digitar("fe b"), "Café Bourbon (222)")

    def test_sem_resultado_mantem_a_selecao(self):
        self.digitar("loja y")
        self.assertEqual(self.digitar("zzz"), "Loja Y")

    def test_mesma_letra_repetida_alterna_entre_os_que_comecam_com_ela(self):
        self.assertEqual(self.digitar("l"), "Loja X - Centro")
        self.assertEqual(self.digitar("l"), "Loja Y")
        self.assertEqual(self.digitar("l"), "Loja X - Centro")

    def test_teclas_de_controle_seguem_o_comportamento_normal(self):
        self.assertIsNone(self.tecla("\r", "Return"))
        self.assertIsNone(self.tecla("", "Down"))
        self.assertIsNone(self.tecla(" ", "space"), "espaço no começo não inicia busca")

    def test_avisa_a_tela_uma_vez_depois_da_pausa(self):
        self.digitar("cafe bourbon")
        self.root.update()
        self.assertEqual(self.avisos, [])
        limite = time.monotonic() + 3
        while not self.avisos and time.monotonic() < limite:
            self.root.update()
            time.sleep(0.02)
        self.assertEqual(self.avisos, ["Café Bourbon (222)"])
