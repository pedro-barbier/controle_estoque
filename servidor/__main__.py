"""Versão servidor (linha de comando) do Controle de Estoque.

Roda como máquina principal num servidor sempre ligado (container Ubuntu no
Proxmox): as máquinas da loja, todas configuradas como secundárias,
sincronizam com ele pela rede interna. Usa só a biblioteca padrão do Python.

    python -m servidor iniciar              # deixa rodando (tmux ou systemd)
    python -m servidor status
    python -m servidor usuarios listar
    python -m servidor backup

Ver docs/DEPLOY-servidor.md.
"""

import argparse
import getpass
import logging
import os
import signal
import socket
import sqlite3
import sys
import threading

from nucleo import db, storage, sync, sync_config
from servidor import backup

VARIAVEL_PASTA_DADOS = "CONTROLE_ESTOQUE_DADOS"



class ErroComando(Exception):
    """Erro de uso mostrado ao usuário sem traceback."""


def _preparar(pasta_dados):
    if pasta_dados:
        db.definir_pasta_dados(pasta_dados)
    # No servidor o primeiro administrador é criado pelo CLI (usuarios criar).
    db.SEMEAR_USUARIOS_INICIAIS = False
    storage.ensure_files()
    db.get_connection()  # aplica as migrações pendentes já ao iniciar, não na primeira sincronização


def _admins():
    return [u["usuario"] for u in storage.listar_usuarios()
            if storage.cargo_do_usuario(u) == storage.CARGO_ADMINISTRADOR]


# --- iniciar -----------------------------------------------------------------

def cmd_iniciar(args):
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%d/%m/%Y %H:%M:%S", stream=sys.stdout,
    )
    log = logging.getLogger("controle_estoque.servidor")

    config = sync_config.carregar()
    porta = args.porta or config["porta_servidor"]
    config.update(papel=sync_config.PAPEL_PRINCIPAL, porta_servidor=porta)
    if not config["nome_maquina"]:
        config["nome_maquina"] = "Servidor"
    chave_nova = not config["chave"]
    if chave_nova:
        config["chave"] = sync_config.gerar_chave()
    sync_config.salvar(config)
    sync.PERMITIR_BANCO_VAZIO = args.permitir_banco_vazio

    try:
        sync.iniciar_servidor(porta)
    except OSError as exc:
        raise ErroComando(
            f"Não foi possível abrir a porta {porta} ({exc}).\n"
            "O servidor já está rodando (veja `python -m servidor status`) ou outro programa usa essa porta."
        ) from exc

    agendador = backup.AgendadorBackup()
    agendador.iniciar()

    log.info("Controle de Estoque — servidor (máquina principal) no ar.")
    log.info("Dados em %s", db.DATA_DIR)
    log.info("Escutando na porta %d. IP para configurar nas máquinas da loja: %s", porta, sync.obter_ip_local())
    log.info("Chave de acesso%s: %s", " (gerada agora)" if chave_nova else "", config["chave"])
    if storage.banco_vazio():
        if args.permitir_banco_vazio:
            log.warning("Banco vazio: sincronizações liberadas por --permitir-banco-vazio (instalação nova).")
        else:
            log.warning(
                "O banco está vazio: as máquinas da loja serão recusadas, para não perderem o histórico. "
                "Copie o estoque.db da principal anterior para %s (ver docs/DEPLOY-servidor.md) ou, "
                "numa loja nova, inicie com --permitir-banco-vazio.", db.DATA_DIR,
            )
    if not _admins():
        log.warning(
            "Nenhum administrador cadastrado. Crie um com: python -m servidor usuarios criar NOME --cargo administrador"
        )
    log.info("Para encerrar: Ctrl+C.")

    parar = threading.Event()

    def _ao_receber_sinal(signum, frame):
        parar.set()

    signal.signal(signal.SIGTERM, _ao_receber_sinal)  # systemctl stop
    try:
        while not parar.wait(1):
            pass
    except KeyboardInterrupt:
        pass
    log.info("Encerrando...")
    agendador.parar()
    sync.parar_servidor()
    log.info("Servidor encerrado.")


# --- status ------------------------------------------------------------------

def _servidor_respondendo(porta):
    try:
        with socket.create_connection(("127.0.0.1", porta), timeout=1):
            return True
    except OSError:
        return False


def cmd_status(args):
    config = sync_config.carregar()
    conn = db.get_connection()

    def contar(sql):
        return conn.execute(sql).fetchone()[0]

    porta = config["porta_servidor"]
    no_ar = _servidor_respondendo(porta)
    print(f"Pasta de dados:  {db.DATA_DIR}")
    print(f"Banco:           {db.DB_PATH} ({os.path.getsize(db.DB_PATH) / 1024:.0f} KB, "
          f"versão {contar('PRAGMA user_version')})")
    print(f"Servidor:        {'no ar' if no_ar else 'PARADO'} na porta {porta} (IP {sync.obter_ip_local()})")
    print(f"Chave de acesso: {config['chave'] or '(ainda não gerada: é criada no primeiro iniciar)'}")
    if storage.banco_vazio():
        print("ATENÇÃO:         banco vazio — as máquinas da loja são recusadas (ver iniciar --permitir-banco-vazio)")
    print()
    print(f"Produtos:        {contar('SELECT COUNT(*) FROM produtos WHERE deletado = 0')}")
    print(f"Clientes:        {contar('SELECT COUNT(*) FROM clientes WHERE deletado = 0')}")
    print(f"Entradas:        {contar('SELECT COUNT(*) FROM entradas')}")
    print(f"Saídas:          {contar('SELECT COUNT(*) FROM saidas')}")
    usuarios = storage.listar_usuarios()
    print(f"Usuários:        {len(usuarios)} ({len(_admins())} administrador(es))")

    print()
    backups = backup.listar_backups()
    if backups:
        print(f"Backups:         {len(backups)} em {backup.pasta_backups()}")
        print(f"Último backup:   {os.path.basename(backups[-1])}")
    else:
        print("Backups:         nenhum ainda")

    print()
    contatos = sync.ultimos_contatos()
    if not contatos:
        print("Nenhuma máquina sincronizou ainda.")
    else:
        print("Última sincronização de cada máquina:")
        for maquina, info in sorted(contatos.items(), key=lambda item: item[1]["quando"], reverse=True):
            print(f"  {info['quando']}  {maquina} ({info['ip']})")


# --- usuarios ----------------------------------------------------------------

def _pedir_senha(confirmar=True):
    senha = getpass.getpass("Senha: ")
    if not senha:
        raise ErroComando("A senha não pode ser vazia.")
    if confirmar and getpass.getpass("Repita a senha: ") != senha:
        raise ErroComando("As senhas não conferem.")
    return senha


def cmd_usuarios_listar(args):
    usuarios = sorted(storage.listar_usuarios(), key=lambda u: u["usuario"].lower())
    if not usuarios:
        print("Nenhum usuário cadastrado.")
        return
    largura = max(len(u["usuario"]) for u in usuarios)
    for u in usuarios:
        print(f"{u['usuario']:<{largura}}  {storage.cargo_do_usuario(u)}")


def cmd_usuarios_criar(args):
    senha = _pedir_senha()
    try:
        storage.criar_usuario(args.nome, senha, cargo=args.cargo)
    except ValueError as exc:
        raise ErroComando(str(exc)) from exc
    print(f"Usuário '{args.nome}' criado ({args.cargo}).")


def cmd_usuarios_senha(args):
    senha = _pedir_senha()
    try:
        storage.atualizar_usuario(args.nome, nova_senha=senha)
    except ValueError as exc:
        raise ErroComando(str(exc)) from exc
    print(f"Senha de '{args.nome}' alterada.")


def cmd_usuarios_cargo(args):
    try:
        storage.atualizar_usuario(args.nome, cargo=args.cargo)
    except ValueError as exc:
        raise ErroComando(str(exc)) from exc
    print(f"'{args.nome}' agora é {args.cargo}.")


def cmd_usuarios_remover(args):
    try:
        storage.remover_usuario(args.nome)
    except ValueError as exc:
        raise ErroComando(str(exc)) from exc
    print(f"Usuário '{args.nome}' removido.")


# --- chave -------------------------------------------------------------------

def cmd_chave(args):
    config = sync_config.carregar()
    if args.nova or not config["chave"]:
        config["chave"] = sync_config.gerar_chave()
        sync_config.salvar(config)
        print(f"Nova chave de acesso: {config['chave']}")
        print("Informe-a em Configurar Sincronização em cada máquina da loja.")
        if _servidor_respondendo(config["porta_servidor"]):
            print("O servidor em execução já passa a exigir a chave nova.")
    else:
        print(config["chave"])


# --- backup ------------------------------------------------------------------

def cmd_backup(args):
    try:
        caminho = backup.fazer_backup(automatico=False)
    except (OSError, sqlite3.Error) as exc:
        raise ErroComando(f"Falha no backup: {exc}") from exc
    print(f"Backup criado: {caminho}")


# --- argumentos ----------------------------------------------------------------

def montar_parser():
    parser = argparse.ArgumentParser(
        prog="python -m servidor",
        description="Controle de Estoque — versão servidor (máquina principal).",
    )
    parser.add_argument(
        "--dados", default=os.environ.get(VARIAVEL_PASTA_DADOS),
        help=f"pasta do banco e da configuração (padrão: variável {VARIAVEL_PASTA_DADOS} "
             "ou a pasta data/ do projeto)",
    )
    comandos = parser.add_subparsers(dest="comando", metavar="COMANDO", required=True)

    p = comandos.add_parser("iniciar", help="sobe o servidor e fica rodando (Ctrl+C para encerrar)")
    p.add_argument("--porta", type=int, help="porta da sincronização (padrão: a configurada, ou 8765)")
    p.add_argument(
        "--permitir-banco-vazio", action="store_true",
        help="aceita sincronizar com o banco vazio (só numa loja nova, sem dados em nenhuma máquina)",
    )
    p.set_defaults(funcao=cmd_iniciar)

    p = comandos.add_parser("chave", help="mostra a chave de acesso das máquinas da loja")
    p.add_argument("--nova", action="store_true", help="gera uma chave nova (a antiga deixa de valer)")
    p.set_defaults(funcao=cmd_chave)

    comandos.add_parser("status", help="mostra o estado do servidor, do banco e das sincronizações") \
        .set_defaults(funcao=cmd_status)

    comandos.add_parser("backup", help="faz um backup manual do banco agora").set_defaults(funcao=cmd_backup)

    p_usuarios = comandos.add_parser("usuarios", help="gerencia os usuários")
    acoes = p_usuarios.add_subparsers(dest="acao", metavar="AÇÃO", required=True)
    acoes.add_parser("listar", help="lista os usuários e seus cargos").set_defaults(funcao=cmd_usuarios_listar)
    p = acoes.add_parser("criar", help="cria um usuário (pede a senha)")
    p.add_argument("nome")
    p.add_argument("--cargo", choices=storage.CARGOS, default=storage.CARGO_COMUM)
    p.set_defaults(funcao=cmd_usuarios_criar)
    p = acoes.add_parser("senha", help="troca a senha de um usuário")
    p.add_argument("nome")
    p.set_defaults(funcao=cmd_usuarios_senha)
    p = acoes.add_parser("cargo", help="muda o cargo de um usuário")
    p.add_argument("nome")
    p.add_argument("cargo", choices=storage.CARGOS)
    p.set_defaults(funcao=cmd_usuarios_cargo)
    p = acoes.add_parser("remover", help="remove um usuário")
    p.add_argument("nome")
    p.set_defaults(funcao=cmd_usuarios_remover)
    return parser


def main(argv=None):
    args = montar_parser().parse_args(argv)
    try:
        _preparar(args.dados)
        args.funcao(args)
    except ErroComando as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
