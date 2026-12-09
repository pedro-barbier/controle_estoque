import io
import os
import sqlite3
import time
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from nucleo import db, storage, sync, sync_config
from servidor import __main__ as cli
from servidor import backup
from tests import util


def rodar(*args, senha=None):
    """Roda a CLI no próprio processo (para poder simular a digitação da senha)."""
    saida = io.StringIO()
    with mock.patch("getpass.getpass", return_value=senha), redirect_stdout(saida), redirect_stderr(saida):
        codigo = cli.main(list(args))
    return codigo, saida.getvalue()


class TesteUsuariosCli(util.TesteComPastas):
    def setUp(self):
        super().setUp()
        self.dados = self.pasta("servidor")

    def test_banco_novo_do_servidor_nao_cria_usuario_com_senha_padrao(self):
        codigo, saida = rodar("--dados", self.dados, "usuarios", "listar")
        self.assertEqual(codigo, 0)
        self.assertIn("Nenhum usuário cadastrado", saida)

    def test_criar_listar_trocar_senha_e_cargo(self):
        self.assertEqual(rodar("--dados", self.dados, "usuarios", "criar", "Pedro", "--cargo", "administrador",
                               senha="s3nha")[0], 0)
        self.assertEqual(rodar("--dados", self.dados, "usuarios", "criar", "Ana", senha="abc")[0], 0)
        codigo, saida = rodar("--dados", self.dados, "usuarios", "listar")
        self.assertIn("Ana    comum", saida)
        self.assertIn("Pedro  administrador", saida)
        self.assertEqual(storage.verificar_login("pedro", "s3nha"), "Pedro")

        rodar("--dados", self.dados, "usuarios", "senha", "Pedro", senha="nova")
        self.assertIsNone(storage.verificar_login("Pedro", "s3nha"))
        self.assertEqual(storage.verificar_login("Pedro", "nova"), "Pedro")

        rodar("--dados", self.dados, "usuarios", "cargo", "Ana", "gerenciador")
        self.assertIn("Ana    gerenciador", rodar("--dados", self.dados, "usuarios", "listar")[1])
        self.assertTrue(storage.usuario_e_gerenciador("Ana"))
        rodar("--dados", self.dados, "usuarios", "cargo", "Ana", "administrador")
        self.assertTrue(storage.usuario_e_admin("Ana"))

    def test_erros_viram_mensagem_sem_traceback(self):
        rodar("--dados", self.dados, "usuarios", "criar", "Pedro", "--cargo", "administrador", senha="x")
        codigo, saida = rodar("--dados", self.dados, "usuarios", "remover", "Pedro")
        self.assertEqual(codigo, 1)
        self.assertIn("último administrador", saida)
        self.assertNotIn("Traceback", saida)
        codigo, saida = rodar("--dados", self.dados, "usuarios", "criar", "Bia", senha="")
        self.assertEqual(codigo, 1)
        self.assertIn("vazia", saida)


class TesteBackup(util.TesteComPastas):
    def setUp(self):
        super().setUp()
        util.criar_banco_v6(self.pasta("dados"))
        util.usar_pasta(self.pasta("dados"))
        storage.ensure_files()
        db.get_connection()  # migra para a versão atual

    def test_backup_e_copia_fiel_do_banco(self):
        caminho = backup.fazer_backup()
        self.assertTrue(os.path.basename(caminho).startswith(backup.PREFIXO_MANUAL))
        conn = sqlite3.connect(caminho)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM saidas").fetchone()[0], 3)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION_ATUAL)
        conn.close()
        self.assertFalse(any(n.endswith(".tmp") for n in os.listdir(backup.pasta_backups())))

    def test_guarda_so_os_ultimos_7_automaticos_e_nunca_apaga_manuais(self):
        os.makedirs(backup.pasta_backups())
        for dia in range(1, 10):
            open(os.path.join(backup.pasta_backups(), f"estoque-auto-2026-11-{dia:02d}.db"), "w").close()
        manual = backup.fazer_backup()
        backup.fazer_backup(automatico=True)  # o de hoje
        automaticos = backup._automaticos()
        self.assertEqual(len(automaticos), 7)
        self.assertNotIn("estoque-auto-2026-11-03.db", automaticos)
        self.assertIn("estoque-auto-2026-11-09.db", automaticos)
        self.assertTrue(os.path.exists(manual))

    def test_agendador_faz_um_backup_por_dia(self):
        agendador = backup.AgendadorBackup()
        self.assertFalse(backup.backup_de_hoje_existe())
        agendador.executar_se_preciso()
        agendador.executar_se_preciso()
        self.assertTrue(backup.backup_de_hoje_existe())
        self.assertEqual(len(backup._automaticos()), 1)

    def test_comando_backup(self):
        codigo, saida = rodar("--dados", self.pasta("dados"), "backup")
        self.assertEqual(codigo, 0)
        self.assertIn("Backup criado", saida)


class TesteServidorRodando(util.TesteComPastas):
    def test_secundaria_sincroniza_e_status_mostra_a_maquina(self):
        dados_servidor = self.pasta("servidor")
        util.criar_banco_v6(dados_servidor)
        porta = util.porta_livre()
        with util.servidor_rodando(dados_servidor, porta) as processo:
            util.usar_pasta(self.pasta("caixa1"), sync_config.PAPEL_SECUNDARIA, porta, nome="Caixa 1")
            resumo = sync.sincronizar("127.0.0.1", porta)
            self.assertEqual(resumo["total_saidas"], 3)
            self.assertEqual(len(storage.listar_produtos()), 2)

            codigo, saida = util.rodar_cli("--dados", dados_servidor, "status")
            self.assertEqual(codigo, 0, saida)
            self.assertIn("no ar", saida)
            self.assertIn("Caixa 1 (127.0.0.1)", saida)
            self.assertIn("Saídas:          3", saida)

            # O servidor faz o backup automático do dia ao subir.
            limite = time.time() + 10
            while not os.listdir(os.path.join(dados_servidor, "backups")) and time.time() < limite:
                time.sleep(0.2)
            self.assertTrue(any(n.startswith("estoque-auto-") for n in os.listdir(os.path.join(dados_servidor, "backups"))))

            # Uma segunda instância na mesma porta falha com mensagem clara.
            codigo, saida = util.rodar_cli("--dados", dados_servidor, "iniciar", "--porta", str(porta))
            self.assertEqual(codigo, 1)
            self.assertIn("já está rodando", saida)
        self.assertEqual(sync_config.carregar()["papel"], sync_config.PAPEL_SECUNDARIA)

        codigo, saida = util.rodar_cli("--dados", dados_servidor, "status")
        self.assertIn("PARADO", saida)
