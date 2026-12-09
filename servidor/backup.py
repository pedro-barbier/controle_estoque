"""Backups do banco no servidor.

Os backups ficam em <pasta de dados>/backups. O automático roda uma vez por
dia enquanto o servidor estiver no ar e guarda só os últimos MANTER_AUTOMATICOS;
os feitos à mão (`python -m servidor backup`) nunca são apagados sozinhos.

Usa a API de backup do SQLite em vez de copiar o arquivo: a cópia sai
consistente mesmo com uma sincronização gravando no banco ao mesmo tempo.
"""

import logging
import os
import sqlite3
import threading
from datetime import datetime

from nucleo import db

log = logging.getLogger("controle_estoque.backup")

MANTER_AUTOMATICOS = 7
PREFIXO_AUTOMATICO = "estoque-auto-"
PREFIXO_MANUAL = "estoque-manual-"
INTERVALO_VERIFICACAO_SEGUNDOS = 60 * 60


def pasta_backups():
    return os.path.join(db.DATA_DIR, "backups")


def fazer_backup(automatico=False):
    """Copia o banco para a pasta de backups e retorna o caminho do arquivo criado."""
    os.makedirs(pasta_backups(), exist_ok=True)
    agora = datetime.now()
    if automatico:
        nome = f"{PREFIXO_AUTOMATICO}{agora:%Y-%m-%d}.db"
    else:
        nome = f"{PREFIXO_MANUAL}{agora:%Y-%m-%d_%H%M%S}.db"
    destino = os.path.join(pasta_backups(), nome)
    temporario = destino + ".tmp"

    origem = sqlite3.connect(db.DB_PATH)
    try:
        copia = sqlite3.connect(temporario)
        try:
            origem.backup(copia)
        finally:
            copia.close()
    finally:
        origem.close()
    os.replace(temporario, destino)

    if automatico:
        remover_automaticos_antigos()
    return destino


def listar_backups():
    """Caminhos dos backups existentes, do mais antigo para o mais recente."""
    if not os.path.isdir(pasta_backups()):
        return []
    arquivos = [
        os.path.join(pasta_backups(), nome) for nome in os.listdir(pasta_backups())
        if nome.endswith(".db") and nome.startswith((PREFIXO_AUTOMATICO, PREFIXO_MANUAL))
    ]
    return sorted(arquivos, key=os.path.getmtime)


def _automaticos():
    # O nome tem a data (AAAA-MM-DD), então a ordem alfabética é a cronológica.
    if not os.path.isdir(pasta_backups()):
        return []
    return sorted(
        nome for nome in os.listdir(pasta_backups())
        if nome.startswith(PREFIXO_AUTOMATICO) and nome.endswith(".db")
    )


def remover_automaticos_antigos(manter=MANTER_AUTOMATICOS):
    for nome in _automaticos()[:-manter]:
        os.remove(os.path.join(pasta_backups(), nome))
        log.info("Backup antigo removido: %s", nome)


def backup_de_hoje_existe():
    return f"{PREFIXO_AUTOMATICO}{datetime.now():%Y-%m-%d}.db" in _automaticos()


class AgendadorBackup:
    """Faz o backup automático do dia assim que o servidor sobe (se ainda não
    houver um) e confere de hora em hora se o dia virou."""

    def __init__(self, intervalo=INTERVALO_VERIFICACAO_SEGUNDOS):
        self.intervalo = intervalo
        self._parar = threading.Event()
        self._thread = None

    def iniciar(self):
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def parar(self):
        self._parar.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _loop(self):
        while True:
            self.executar_se_preciso()
            if self._parar.wait(self.intervalo):
                return

    def executar_se_preciso(self):
        if backup_de_hoje_existe():
            return
        try:
            caminho = fazer_backup(automatico=True)
        except (OSError, sqlite3.Error):
            log.exception("Falha no backup automático")
            return
        log.info("Backup automático criado: %s", caminho)
