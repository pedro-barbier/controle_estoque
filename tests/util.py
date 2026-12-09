"""Apoio aos testes: bancos temporários e um servidor real num subprocesso.

O nucleo guarda a pasta de dados em variáveis de módulo, então um processo só
enxerga um banco por vez. Os testes de sincronização rodam a principal como
subprocesso (`python -m servidor iniciar`) e a secundária no processo do teste.
"""

import contextlib
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

from nucleo import db, sync_config

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def porta_livre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def usar_pasta(pasta, papel=sync_config.PAPEL_ISOLADO, porta=8765, nome=""):
    """Aponta o nucleo deste processo para `pasta`, com o papel informado."""
    db.definir_pasta_dados(pasta)
    sync_config.salvar({
        "papel": papel, "porta_servidor": porta, "principal_ip": "127.0.0.1",
        "principal_porta": porta, "nome_maquina": nome or papel,
    })


def criar_banco_v6(pasta):
    """Banco no formato anterior às alterações de registro (schema v6), com
    produtos, clientes, usuários e movimentos — como o de uma loja em uso."""
    os.makedirs(pasta, exist_ok=True)
    conn = sqlite3.connect(os.path.join(pasta, "estoque.db"))
    schema_v6 = (
        db.SCHEMA_SQL
        .replace(",\n    alterado_por  TEXT NOT NULL DEFAULT '',\n    alterado_em   TEXT NOT NULL DEFAULT ''", "")
        .replace(f"PRAGMA user_version = {db.SCHEMA_VERSION_ATUAL}", "PRAGMA user_version = 6")
    )
    assert "alterado" not in schema_v6
    conn.executescript(schema_v6)
    salt = "sal"
    for usuario, admin in (("Pedro", 1), ("Ana", 0)):
        conn.execute(
            "INSERT INTO usuarios (usuario, senha_hash, salt, admin, atualizado_em) VALUES (?, ?, ?, ?, ?)",
            (usuario, db.hash_senha("senha", salt), salt, admin, "2026-01-01 00:00:00.000000"),
        )
    conn.execute("INSERT INTO produtos (codigo_barras, nome) VALUES ('111', 'Café A'), ('222', 'Café B')")
    conn.execute("INSERT INTO clientes (nome, unidade) VALUES ('Loja X', 'Centro'), ('Loja Y', '')")
    for i, (codigo, nome) in enumerate([("111", "Café A"), ("222", "Café B"), ("111", "Café A")]):
        conn.execute(
            "INSERT INTO saidas (uuid, data_hora, codigo_barras, nome, quantidade, cliente, data_entrega, usuario, "
            "origem) VALUES (?, '2026-11-01 10:00:00', ?, ?, ?, 'Loja X - Centro', '02/11/2026', 'Ana', 'principal')",
            (f"s{i}", codigo, nome, 5 + i),
        )
    conn.execute(
        "INSERT INTO entradas (uuid, data_hora, codigo_barras, nome, quantidade, usuario, origem, origem_entrada, "
        "cliente) VALUES ('e0', '2026-10-30 09:00:00', '111', 'Café A', 20, 'Ana', 'principal', 'Reabastecimento', '')"
    )
    conn.execute(
        "INSERT INTO entradas (uuid, data_hora, codigo_barras, nome, quantidade, usuario, origem, origem_entrada, "
        "cliente) VALUES ('e1', '2026-10-31 09:00:00', '222', 'Café B', 3, 'Ana', 'principal', 'Retorno', 'Loja Y')"
    )
    conn.commit()
    conn.close()


def rodar_cli(*args, entrada=None):
    """Roda `python -m servidor ...` num subprocesso e retorna (código, saída)."""
    resultado = subprocess.run(
        [sys.executable, "-m", "servidor", *args], cwd=RAIZ, input=entrada,
        capture_output=True, text=True, encoding="utf-8", timeout=60,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    return resultado.returncode, resultado.stdout + resultado.stderr


@contextlib.contextmanager
def servidor_rodando(pasta, porta):
    """Sobe `python -m servidor --dados pasta iniciar --porta porta` e espera a porta abrir."""
    processo = subprocess.Popen(
        [sys.executable, "-m", "servidor", "--dados", pasta, "iniciar", "--porta", str(porta)],
        cwd=RAIZ, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
    )
    try:
        limite = time.time() + 20
        while True:
            if processo.poll() is not None:
                raise RuntimeError(f"servidor encerrou ao iniciar:\n{processo.stdout.read()}")
            try:
                with socket.create_connection(("127.0.0.1", porta), timeout=0.5):
                    break
            except OSError:
                if time.time() > limite:
                    raise RuntimeError("servidor não abriu a porta a tempo")
                time.sleep(0.2)
        yield processo
    finally:
        processo.terminate()
        try:
            processo.wait(timeout=10)
        except subprocess.TimeoutExpired:
            processo.kill()
        processo.stdout.close()


class TesteComPastas(unittest.TestCase):
    """Cria uma pasta temporária por teste e restaura o nucleo ao final."""

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="controle_estoque_teste_")
        self._pasta_original = db.DATA_DIR
        self._semear_original = db.SEMEAR_USUARIOS_INICIAIS

    def tearDown(self):
        db.definir_pasta_dados(self._pasta_original)
        db.SEMEAR_USUARIOS_INICIAIS = self._semear_original
        shutil.rmtree(self.base, ignore_errors=True)

    def pasta(self, nome):
        return os.path.join(self.base, nome)
