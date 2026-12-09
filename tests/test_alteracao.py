"""Alteração de registros por administradores (controle_estoque-052), com
sincronização real entre uma secundária e o servidor."""

import os
import sqlite3
import time

from nucleo import db, storage, sync, sync_config
from tests import util


def ordem():
    return [m["uuid"] for m in storage.listar_movimentos()]


class TesteAlteracao(util.TesteComPastas):
    def setUp(self):
        super().setUp()
        self.dados_servidor = self.pasta("servidor")
        util.criar_banco_v6(self.dados_servidor)
        self.porta = util.porta_livre()

    def banco_servidor(self):
        conn = sqlite3.connect(os.path.join(self.dados_servidor, "estoque.db"))
        conn.row_factory = sqlite3.Row
        return conn

    def test_alteracao_na_secundaria_chega_ao_servidor(self):
        with util.servidor_rodando(self.dados_servidor, self.porta):
            util.usar_pasta(self.pasta("caixa"), sync_config.PAPEL_SECUNDARIA, self.porta)
            sync.sincronizar("127.0.0.1", self.porta)
            antes = ordem()

            self.assertTrue(storage.alterar_movimento(
                "saida", "s1", "111", "Café A", 9, "Loja Y", "05/11/2026", admin="Pedro"))
            m = next(m for m in storage.listar_movimentos() if m["uuid"] == "s1")
            self.assertEqual(m["usuario"], "Ana [Pedro]")
            self.assertEqual(ordem(), antes, "registro mudou de posição")
            self.assertEqual([s["uuid"] for s in storage.movimentos_pendentes()["saidas"]], ["s1"])

            time.sleep(0.01)
            storage.alterar_movimento("saida", "s1", "111", "Café A", 10, "Loja Y", "05/11/2026", admin="Maria")
            # Reabastecimento não guarda cliente; Retorno guarda.
            storage.alterar_movimento("entrada", "e0", "222", "Café B", 21, "Loja X - Centro", "", admin="Pedro")
            storage.alterar_movimento("entrada", "e1", "222", "Café B", 4, "Loja X - Centro", "", admin="Pedro")
            sync.sincronizar("127.0.0.1", self.porta)

            conn = self.banco_servidor()
            r = conn.execute("SELECT * FROM saidas WHERE uuid = 's1'").fetchone()
            self.assertEqual((r["quantidade"], r["cliente"], r["data_entrega"], r["usuario"], r["alterado_por"]),
                             (10, "Loja Y", "05/11/2026", "Ana", "Maria"))
            r = conn.execute("SELECT * FROM entradas WHERE uuid = 'e0'").fetchone()
            self.assertEqual((r["codigo_barras"], r["quantidade"], r["cliente"]), ("222", 21, ""))
            r = conn.execute("SELECT * FROM entradas WHERE uuid = 'e1'").fetchone()
            self.assertEqual((r["quantidade"], r["cliente"]), (4, "Loja X - Centro"))
            self.assertEqual([r[0] for r in conn.execute("SELECT uuid FROM saidas ORDER BY id")], ["s0", "s1", "s2"])
            conn.close()
            self.assertEqual(storage.movimentos_pendentes()["saidas"], [])
            self.assertEqual(ordem(), antes)

    def test_versao_antiga_reenviada_nao_desfaz_alteracao_mais_nova(self):
        with util.servidor_rodando(self.dados_servidor, self.porta):
            util.usar_pasta(self.pasta("caixa"), sync_config.PAPEL_SECUNDARIA, self.porta)
            sync.sincronizar("127.0.0.1", self.porta)
            storage.alterar_movimento("saida", "s1", "111", "Café A", 10, "Loja Y", "05/11/2026", admin="Maria")
            sync.sincronizar("127.0.0.1", self.porta)

            conn = self.banco_servidor()
            antiga = dict(conn.execute("SELECT * FROM saidas WHERE uuid = 's1'").fetchone())
            antiga.update(quantidade=1, alterado_por="Velho", alterado_em="2000-01-01 00:00:00.000000")
            sync._requisicao_json(f"http://127.0.0.1:{self.porta}/sync/push",
                                  dados={"saidas": [antiga], "entradas": [], "usuarios": [], "exclusoes": []},
                                  chave=util.CHAVE_TESTE)
            r = conn.execute("SELECT quantidade, alterado_por FROM saidas WHERE uuid = 's1'").fetchone()
            self.assertEqual((r[0], r[1]), (10, "Maria"))
            conn.close()

    def test_alterar_registro_excluido_no_servidor_nao_o_ressuscita(self):
        with util.servidor_rodando(self.dados_servidor, self.porta):
            util.usar_pasta(self.pasta("caixa"), sync_config.PAPEL_SECUNDARIA, self.porta)
            sync.sincronizar("127.0.0.1", self.porta)
            conn = self.banco_servidor()
            conn.execute("INSERT INTO movimentos_excluidos (uuid, tipo, excluido_em, usuario) "
                         "VALUES ('s2', 'saida', '2026-12-01', 'Pedro')")
            conn.execute("DELETE FROM saidas WHERE uuid = 's2'")
            conn.commit()
            storage.alterar_movimento("saida", "s2", "222", "Café B", 99, "Loja Y", "05/11/2026", admin="Pedro")
            sync.sincronizar("127.0.0.1", self.porta)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM saidas WHERE uuid = 's2'").fetchone()[0], 0)
            conn.close()
            self.assertFalse(storage.alterar_movimento("saida", "s2", "222", "Café B", 1, "", "", admin="Pedro"))

    def test_alteracao_numa_maquina_principal_ou_isolada(self):
        util.usar_pasta(self.dados_servidor, sync_config.PAPEL_PRINCIPAL)
        storage.alterar_movimento("entrada", "e1", "111", "Café A", 7, "Loja Y", "", admin="Pedro")
        m = next(m for m in storage.listar_movimentos() if m["uuid"] == "e1")
        self.assertEqual((m["quantidade"], m["usuario"]), ("7", "Ana [Pedro]"))
        r = db.get_connection().execute("SELECT sincronizado FROM entradas WHERE uuid = 'e1'").fetchone()
        self.assertEqual(r[0], 1)
