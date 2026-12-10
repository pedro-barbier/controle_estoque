"""Filtro "Quantidades reais" da visualização do estoque."""

from nucleo import db, storage
from tests import util


class TesteQuantidadesReais(util.TesteComPastas):
    def setUp(self):
        super().setUp()
        util.criar_banco_v6(self.pasta("loja"))
        util.usar_pasta(self.pasta("loja"))

    def quantidades(self):
        return {q["codigo_barras"]: (q["nome"], q["quantidade"]) for q in storage.calcular_quantidades_reais()}

    def lancar(self, codigo, nome, entrada, saida=0):
        storage.registrar_entrada([{"codigo_barras": codigo, "nome": nome, "quantidade": entrada}],
                                  "Reabastecimento", "", "Pedro")
        if saida:
            storage.registrar_saida([{"codigo_barras": codigo, "nome": nome, "quantidade": saida}],
                                    "Loja Y", "05/12/2026", "Pedro")

    def test_codigo_de_produto_removido_reaproveitado_para_uma_caixa_nao_aparece(self):
        antes = self.quantidades()
        storage.adicionar_produto("C5", "TESTE", "1", "unidades", False, None)
        self.lancar("C5", "TESTE", 1, 1)
        storage.remover_produto("C5")
        storage.adicionar_produto("C5", "Caixa Chá Frutas Vermelhas", "10", "kg", True, "10", "111")
        self.assertNotIn("C5", self.quantidades())
        self.assertEqual(self.quantidades(), antes)

    def test_produto_removido_nao_aparece_mesmo_com_saldo(self):
        storage.adicionar_produto("333", "Café C", "500", "g", False, None)
        self.lancar("333", "Café C", 5)
        self.assertEqual(self.quantidades()["333"], ("Café C", 5))
        storage.remover_produto("333")
        self.assertNotIn("333", self.quantidades())

    def test_registro_de_produto_apagado_na_versao_antiga_nao_aparece(self):
        # Antes do schema v8 a remoção apagava a linha do produto, mas não os registros.
        self.lancar("999", "Produto apagado", 3)
        self.assertNotIn("999", self.quantidades())

    def test_usa_o_nome_do_cadastro(self):
        nome_antigo, saldo = self.quantidades()["111"]
        conn = db.get_connection()
        conn.execute("UPDATE produtos SET nome = 'Café A (novo nome)' WHERE codigo_barras = '111'")
        conn.commit()
        self.assertEqual(self.quantidades()["111"], ("Café A (novo nome)", saldo))
