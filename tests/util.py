"""Apoio aos testes: bancos temporários e um servidor real num subprocesso.

O nucleo guarda a pasta de dados em variáveis de módulo, então um processo só
enxerga um banco por vez. Os testes de sincronização rodam a principal como
subprocesso (`python -m servidor iniciar`) e a secundária no processo do teste.
"""

import contextlib
import json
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

# Schema de um banco da versão 6 (antes das alterações de registro e do
# cargo de gerenciador), fixo aqui para testar as migrações a partir dele.
SCHEMA_V6 = """
CREATE TABLE produtos (
    codigo_barras       TEXT PRIMARY KEY,
    nome                TEXT NOT NULL,
    valor               REAL NOT NULL DEFAULT 0,
    unidade_medida      TEXT NOT NULL DEFAULT 'g',
    e_caixa             INTEGER NOT NULL DEFAULT 0 CHECK (e_caixa IN (0, 1)),
    quantidade_pacotes  INTEGER,
    produto_relacionado TEXT REFERENCES produtos(codigo_barras) ON DELETE SET NULL
);

CREATE TABLE entradas (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uuid          TEXT NOT NULL,
    data_hora     TEXT NOT NULL,
    codigo_barras TEXT NOT NULL,
    nome          TEXT NOT NULL,
    quantidade    INTEGER NOT NULL,
    usuario       TEXT NOT NULL,
    origem        TEXT NOT NULL DEFAULT '',
    sincronizado  INTEGER NOT NULL DEFAULT 1,
    origem_entrada TEXT NOT NULL DEFAULT '',
    cliente       TEXT NOT NULL DEFAULT ''
);
CREATE INDEX idx_entradas_data_hora     ON entradas(data_hora);
CREATE INDEX idx_entradas_codigo_barras ON entradas(codigo_barras);
CREATE UNIQUE INDEX idx_entradas_uuid   ON entradas(uuid);

CREATE TABLE saidas (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uuid          TEXT NOT NULL,
    data_hora     TEXT NOT NULL,
    codigo_barras TEXT NOT NULL,
    nome          TEXT NOT NULL,
    quantidade    INTEGER NOT NULL,
    cliente       TEXT NOT NULL DEFAULT '',
    data_entrega  TEXT NOT NULL DEFAULT '',
    usuario       TEXT NOT NULL,
    origem        TEXT NOT NULL DEFAULT '',
    sincronizado  INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX idx_saidas_data_hora     ON saidas(data_hora);
CREATE INDEX idx_saidas_codigo_barras ON saidas(codigo_barras);
CREATE UNIQUE INDEX idx_saidas_uuid   ON saidas(uuid);

CREATE TABLE clientes (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    nome    TEXT NOT NULL,
    unidade TEXT NOT NULL DEFAULT ''
);

CREATE TABLE usuarios (
    usuario       TEXT PRIMARY KEY,
    senha_hash    TEXT NOT NULL,
    salt          TEXT NOT NULL,
    admin         INTEGER NOT NULL DEFAULT 0 CHECK (admin IN (0, 1)),
    atualizado_em TEXT NOT NULL DEFAULT '',
    deletado      INTEGER NOT NULL DEFAULT 0 CHECK (deletado IN (0, 1))
);

CREATE TABLE movimentos_excluidos (
    uuid         TEXT PRIMARY KEY,
    tipo         TEXT NOT NULL CHECK (tipo IN ('entrada', 'saida')),
    excluido_em  TEXT NOT NULL,
    usuario      TEXT NOT NULL,
    sincronizado INTEGER NOT NULL DEFAULT 1
);

PRAGMA user_version = 6;
"""


# Chave de acesso dos servidores de teste (gravada antes de subir cada um).
CHAVE_TESTE = "test-chav-e123"


def porta_livre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def usar_pasta(pasta, papel=sync_config.PAPEL_ISOLADO, porta=8765, nome="", chave=CHAVE_TESTE):
    """Aponta o nucleo deste processo para `pasta`, com o papel informado."""
    db.definir_pasta_dados(pasta)
    sync_config.salvar({
        "papel": papel, "porta_servidor": porta, "principal_ip": "127.0.0.1",
        "principal_porta": porta, "nome_maquina": nome or papel, "chave": chave,
    })


def criar_banco_v6(pasta):
    """Banco no formato anterior às alterações de registro (schema v6), com
    produtos, clientes, usuários e movimentos — como o de uma loja em uso."""
    os.makedirs(pasta, exist_ok=True)
    conn = sqlite3.connect(os.path.join(pasta, "estoque.db"))
    conn.executescript(SCHEMA_V6)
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
def servidor_rodando(pasta, porta, *argumentos):
    """Sobe `python -m servidor --dados pasta iniciar --porta porta` e espera a porta abrir."""
    os.makedirs(pasta, exist_ok=True)
    caminho_config = os.path.join(pasta, "sync_config.json")
    if not os.path.exists(caminho_config):
        with open(caminho_config, "w", encoding="utf-8") as f:
            json.dump({"papel": "principal", "porta_servidor": porta, "chave": CHAVE_TESTE}, f)
    processo = subprocess.Popen(
        [sys.executable, "-m", "servidor", "--dados", pasta, "iniciar", "--porta", str(porta), *argumentos],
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
