"""Leitura e escrita dos dados da aplicação em um banco SQLite local (data/estoque.db)."""

import functools
import hmac
import secrets
import threading
import uuid as uuid_lib
from datetime import datetime

from nucleo import db, sync_config

# Numa secundária, a sincronização (nucleo/sync.py) envia o que é local e depois
# substitui as tabelas inteiras pelo retorno da principal — algo gravado
# localmente entre esses dois passos seria apagado. Como o sync automático
# roda numa thread própria, o sync e as escritas que entram no push
# compartilham este lock: uma gravação feita durante um sync espera ele terminar.
lock_sincronizacao = threading.RLock()

# De onde veio uma entrada de estoque. Em Retorno e Troca, a entrada também
# registra o cliente que devolveu o produto ou pediu a troca.
ORIGENS_ENTRADA = ("Reabastecimento", "Retorno", "Troca")
ORIGENS_COM_CLIENTE = ("Retorno", "Troca")


def _com_lock_sincronizacao(funcao):
    @functools.wraps(funcao)
    def _envolvida(*args, **kwargs):
        with lock_sincronizacao:
            return funcao(*args, **kwargs)
    return _envolvida


def ensure_files():
    db.ensure_db()


def _timestamp_atual():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")


# Cargos de usuário, do menor para o maior. Comum registra entradas e saídas;
# gerenciador também cadastra/remove produtos e clientes; administrador faz
# tudo isso e ainda gerencia usuários, altera/exclui registros e reseta o estoque.
CARGO_COMUM = "comum"
CARGO_GERENCIADOR = "gerenciador"
CARGO_ADMINISTRADOR = "administrador"
CARGOS = (CARGO_COMUM, CARGO_GERENCIADOR, CARGO_ADMINISTRADOR)
NOMES_CARGOS = {CARGO_COMUM: "Comum", CARGO_GERENCIADOR: "Gerenciador(a)", CARGO_ADMINISTRADOR: "Administrador(a)"}


def cargo_do_usuario(usuario):
    """Cargo de um dict de usuário (como os de `listar_usuarios`)."""
    if usuario["admin"]:
        return CARGO_ADMINISTRADOR
    if usuario.get("gerenciador"):
        return CARGO_GERENCIADOR
    return CARGO_COMUM


def _flags_do_cargo(cargo):
    if cargo not in CARGOS:
        raise ValueError(f"Cargo inválido: {cargo!r}.")
    return (1 if cargo == CARGO_ADMINISTRADOR else 0, 1 if cargo == CARGO_GERENCIADOR else 0)


def listar_usuarios():
    ensure_files()
    conn = db.get_connection()
    rows = conn.execute(
        "SELECT usuario, senha_hash, salt, admin, gerenciador FROM usuarios WHERE deletado = 0"
    ).fetchall()
    return [dict(row) for row in rows]


def verificar_login(usuario, senha):
    """Retorna o nome de usuário canônico (como gravado no banco) em caso de
    sucesso, ou None se usuário/senha inválidos."""
    usuario_norm = (usuario or "").strip().lower()
    for u in listar_usuarios():
        if u["usuario"].strip().lower() == usuario_norm:
            calculado = db.hash_senha(senha, u["salt"])
            if hmac.compare_digest(calculado, u["senha_hash"]):
                return u["usuario"]
            return None
    return None


def usuario_e_admin(usuario):
    u = _buscar_usuario(usuario)
    return bool(u) and cargo_do_usuario(u) == CARGO_ADMINISTRADOR


def usuario_e_gerenciador(usuario):
    """Pode cadastrar/remover produtos e clientes: gerenciador ou administrador."""
    u = _buscar_usuario(usuario)
    return bool(u) and cargo_do_usuario(u) in (CARGO_GERENCIADOR, CARGO_ADMINISTRADOR)


def _buscar_usuario(usuario):
    usuario_norm = (usuario or "").strip().lower()
    for u in listar_usuarios():
        if u["usuario"].strip().lower() == usuario_norm:
            return u
    return None


def _total_admins(excluir_usuario=None):
    excluir_norm = (excluir_usuario or "").strip().lower()
    return sum(
        1 for u in listar_usuarios()
        if u["admin"] and u["usuario"].strip().lower() != excluir_norm
    )


def _buscar_usuario_linha_bruta(usuario):
    """Busca a linha de usuarios por nome (normalizado), incluindo removidos
    (deletado=1) — usado por `criar_usuario` para decidir entre INSERT e
    UPDATE, já que 'usuario' é chave primária e um nome removido nesta
    máquina mas ainda não sincronizado continua ocupando a linha."""
    usuario_norm = (usuario or "").strip().lower()
    conn = db.get_connection()
    return conn.execute("SELECT usuario FROM usuarios WHERE lower(usuario) = ?", (usuario_norm,)).fetchone()


@_com_lock_sincronizacao
def criar_usuario(usuario, senha, cargo=CARGO_COMUM):
    """Cria um novo usuário. Levanta ValueError se já houver um usuário ativo com esse nome."""
    ensure_files()
    admin, gerenciador = _flags_do_cargo(cargo)
    usuario = (usuario or "").strip()
    if not usuario:
        raise ValueError("Informe o nome de usuário.")
    if not senha:
        raise ValueError("Informe a senha.")
    if _buscar_usuario(usuario):
        raise ValueError(f"Já existe um usuário chamado '{usuario}'.")
    salt = secrets.token_hex(16)
    senha_hash = db.hash_senha(senha, salt)
    agora = _timestamp_atual()
    conn = db.get_connection()
    existente = _buscar_usuario_linha_bruta(usuario)
    if existente:
        conn.execute(
            "UPDATE usuarios SET usuario = ?, senha_hash = ?, salt = ?, admin = ?, gerenciador = ?, "
            "atualizado_em = ?, deletado = 0 WHERE usuario = ?",
            (usuario, senha_hash, salt, admin, gerenciador, agora, existente["usuario"]),
        )
    else:
        conn.execute(
            "INSERT INTO usuarios (usuario, senha_hash, salt, admin, gerenciador, atualizado_em, deletado) "
            "VALUES (?, ?, ?, ?, ?, ?, 0)",
            (usuario, senha_hash, salt, admin, gerenciador, agora),
        )
    conn.commit()


@_com_lock_sincronizacao
def atualizar_usuario(usuario_atual, novo_usuario=None, nova_senha=None, cargo=None):
    """Atualiza nome/senha/cargo de um usuário existente.

    Movimentações passadas (entradas/saidas.usuario) guardam o nome de quem
    agiu na hora, não uma referência viva ao usuário — renomear aqui não
    reescreve o histórico, de propósito, para preservar a auditoria original.
    """
    ensure_files()
    atual = _buscar_usuario(usuario_atual)
    if not atual:
        raise ValueError(f"Usuário '{usuario_atual}' não encontrado.")

    if cargo is not None:
        admin, gerenciador = _flags_do_cargo(cargo)
        if not admin and bool(atual["admin"]) and _total_admins(excluir_usuario=usuario_atual) == 0:
            raise ValueError("Não é possível remover o último administrador do sistema.")

    conn = db.get_connection()
    agora = _timestamp_atual()
    if novo_usuario is not None:
        novo_usuario = novo_usuario.strip()
        if not novo_usuario:
            raise ValueError("Informe o nome de usuário.")
        if novo_usuario.strip().lower() != usuario_atual.strip().lower() and _buscar_usuario(novo_usuario):
            raise ValueError(f"Já existe um usuário chamado '{novo_usuario}'.")
        conn.execute(
            "UPDATE usuarios SET usuario = ?, atualizado_em = ? WHERE usuario = ?",
            (novo_usuario, agora, atual["usuario"]),
        )
        atual_nome = novo_usuario
    else:
        atual_nome = atual["usuario"]

    if nova_senha:
        salt = secrets.token_hex(16)
        conn.execute(
            "UPDATE usuarios SET senha_hash = ?, salt = ?, atualizado_em = ? WHERE usuario = ?",
            (db.hash_senha(nova_senha, salt), salt, agora, atual_nome),
        )

    if cargo is not None:
        conn.execute(
            "UPDATE usuarios SET admin = ?, gerenciador = ?, atualizado_em = ? WHERE usuario = ?",
            (admin, gerenciador, agora, atual_nome),
        )

    conn.commit()


@_com_lock_sincronizacao
def remover_usuario(usuario):
    """Remove um usuário (soft-delete: marca `deletado` em vez de apagar a linha),
    para que a remoção em si se propague para as outras máquinas na próxima
    sincronização (ver `mesclar_usuarios`)."""
    ensure_files()
    atual = _buscar_usuario(usuario)
    if not atual:
        raise ValueError(f"Usuário '{usuario}' não encontrado.")
    if bool(atual["admin"]) and _total_admins(excluir_usuario=usuario) == 0:
        raise ValueError("Não é possível remover o último administrador do sistema.")
    conn = db.get_connection()
    conn.execute(
        "UPDATE usuarios SET deletado = 1, atualizado_em = ? WHERE usuario = ?",
        (_timestamp_atual(), atual["usuario"]),
    )
    conn.commit()


def _produto_row_to_dict(row):
    return {
        "codigo_barras": row["codigo_barras"],
        "nome": row["nome"],
        "valor": str(row["valor"]),
        "unidade_medida": row["unidade_medida"],
        "e_caixa": "sim" if row["e_caixa"] else "nao",
        "quantidade_pacotes": str(row["quantidade_pacotes"]) if row["quantidade_pacotes"] is not None else "",
        "produto_relacionado": row["produto_relacionado"] or "",
    }


# Produtos e clientes removidos ficam no banco com deletado=1 (soft-delete),
# para a remoção chegar às outras máquinas na sincronização (ver
# `mesclar_produtos`/`mesclar_clientes`); as listagens os ignoram.

def listar_produtos():
    ensure_files()
    conn = db.get_connection()
    rows = conn.execute("SELECT * FROM produtos WHERE deletado = 0").fetchall()
    return [_produto_row_to_dict(row) for row in rows]


def buscar_produto(codigo_barras):
    ensure_files()
    conn = db.get_connection()
    row = conn.execute(
        "SELECT * FROM produtos WHERE codigo_barras = ? AND deletado = 0", (codigo_barras,)
    ).fetchone()
    return _produto_row_to_dict(row) if row else None


@_com_lock_sincronizacao
def adicionar_produto(codigo_barras, nome, valor, unidade_medida, e_caixa, quantidade_pacotes, produto_relacionado=""):
    """Cadastra um produto. Um código removido antes volta a valer com os dados novos."""
    ensure_files()
    conn = db.get_connection()
    valores = _valores_produto(nome, valor, unidade_medida, e_caixa, quantidade_pacotes, produto_relacionado)
    removido = conn.execute(
        "SELECT 1 FROM produtos WHERE codigo_barras = ? AND deletado = 1", (codigo_barras,)
    ).fetchone()
    if removido:
        conn.execute(
            "UPDATE produtos SET nome = ?, valor = ?, unidade_medida = ?, e_caixa = ?, quantidade_pacotes = ?, "
            "produto_relacionado = ?, atualizado_em = ?, deletado = 0 WHERE codigo_barras = ?",
            (*valores, codigo_barras),
        )
    else:
        conn.execute(
            "INSERT INTO produtos (nome, valor, unidade_medida, e_caixa, quantidade_pacotes, produto_relacionado, "
            "atualizado_em, codigo_barras) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (*valores, codigo_barras),
        )
    conn.commit()


def _valores_produto(nome, valor, unidade_medida, e_caixa, quantidade_pacotes, produto_relacionado):
    return (
        nome,
        float(valor),
        unidade_medida,
        1 if e_caixa else 0,
        int(quantidade_pacotes) if e_caixa and quantidade_pacotes not in (None, "") else None,
        produto_relacionado if e_caixa and produto_relacionado else None,
        _timestamp_atual(),
    )


# Renomear um cliente ou produto renomeia também os registros de entrada/saída
# já lançados com ele (que guardam o nome como texto). Os registros não são
# marcados como alterados por um administrador (alterado_por/alterado_em ficam
# como estão): na máquina que renomeia, os ainda não enviados seguem com o nome
# novo; na principal, `mesclar_clientes`/`mesclar_produtos` repetem a
# renomeação ao receber o cadastro novo, e as demais máquinas recebem os
# registros já renomeados na cópia completa.

def _renomear_cliente_nos_registros(conn, nome_antigo, nome_novo):
    if not nome_antigo or nome_antigo == nome_novo:
        return 0
    return sum(
        conn.execute(f"UPDATE {tabela} SET cliente = ? WHERE cliente = ?", (nome_novo, nome_antigo)).rowcount
        for tabela in ("entradas", "saidas")
    )


def _renomear_produto_nos_registros(conn, codigo_barras, nome_antigo, nome_novo):
    # Só os registros com o nome antigo: um código reaproveitado pode ter
    # registros de outro produto, já removido (ex.: "TESTE" no código C5).
    if not nome_antigo or nome_antigo == nome_novo:
        return 0
    return sum(
        conn.execute(
            f"UPDATE {tabela} SET nome = ? WHERE codigo_barras = ? AND nome = ?",
            (nome_novo, codigo_barras, nome_antigo),
        ).rowcount
        for tabela in ("entradas", "saidas")
    )


def contar_registros_do_cliente(nome_completo):
    """Quantas entradas/saídas foram lançadas com esse cliente (nome completo)."""
    ensure_files()
    conn = db.get_connection()
    return sum(
        conn.execute(f"SELECT COUNT(*) FROM {tabela} WHERE cliente = ?", (nome_completo,)).fetchone()[0]
        for tabela in ("entradas", "saidas")
    )


def contar_registros_do_produto(codigo_barras, nome):
    """Quantas entradas/saídas foram lançadas com esse código e esse nome."""
    ensure_files()
    conn = db.get_connection()
    return sum(
        conn.execute(
            f"SELECT COUNT(*) FROM {tabela} WHERE codigo_barras = ? AND nome = ?", (codigo_barras, nome),
        ).fetchone()[0]
        for tabela in ("entradas", "saidas")
    )


def caixas_do_produto(codigo_barras):
    """Caixas ativas cujo produto relacionado é esse código (nome e código de cada uma)."""
    ensure_files()
    conn = db.get_connection()
    return [
        {"codigo_barras": r["codigo_barras"], "nome": r["nome"]}
        for r in conn.execute(
            "SELECT codigo_barras, nome FROM produtos WHERE deletado = 0 AND e_caixa = 1 "
            "AND produto_relacionado = ? ORDER BY nome", (codigo_barras,),
        )
    ]


def _descrever_caixas(caixas):
    return ", ".join(f"{c['nome']} ({c['codigo_barras']})" for c in caixas)


@_com_lock_sincronizacao
def alterar_produto(codigo_barras, nome, valor, unidade_medida, e_caixa, quantidade_pacotes, produto_relacionado=""):
    """Altera os dados de um produto cadastrado (o código de barras não muda).
    Se o nome mudar, os registros de entrada/saída já lançados com ele passam
    a ter o nome novo.

    Retorna False se o produto não existe mais (ex.: removido em outra máquina
    e já sincronizado). Levanta ValueError se a alteração deixaria uma caixa
    inválida: um produto que é o relacionado de caixas não pode virar caixa, e
    uma caixa não pode ter a si mesma como produto relacionado.
    """
    ensure_files()
    if e_caixa:
        if produto_relacionado == codigo_barras:
            raise ValueError("Uma caixa não pode ter a si mesma como produto relacionado.")
        caixas = caixas_do_produto(codigo_barras)
        if caixas:
            raise ValueError(
                "Este produto é o produto relacionado das caixas: " + _descrever_caixas(caixas)
                + ". Ele não pode virar caixa enquanto elas apontarem para ele."
            )
    conn = db.get_connection()
    atual = conn.execute(
        "SELECT nome FROM produtos WHERE codigo_barras = ? AND deletado = 0", (codigo_barras,)
    ).fetchone()
    if not atual:
        return False
    conn.execute(
        "UPDATE produtos SET nome = ?, valor = ?, unidade_medida = ?, e_caixa = ?, quantidade_pacotes = ?, "
        "produto_relacionado = ?, atualizado_em = ? WHERE codigo_barras = ? AND deletado = 0",
        (*_valores_produto(nome, valor, unidade_medida, e_caixa, quantidade_pacotes, produto_relacionado),
         codigo_barras),
    )
    _renomear_produto_nos_registros(conn, codigo_barras, atual["nome"], nome)
    conn.commit()
    return True


@_com_lock_sincronizacao
def remover_produto(codigo_barras):
    """Remove o produto (soft-delete). Levanta ValueError se ele for o produto
    relacionado de alguma caixa ativa: a caixa ficaria sem produto para lançar."""
    ensure_files()
    caixas = caixas_do_produto(codigo_barras)
    if caixas:
        raise ValueError(
            "Este produto é o produto relacionado das caixas: " + _descrever_caixas(caixas)
            + ". Remova essas caixas ou troque o produto relacionado delas antes."
        )
    conn = db.get_connection()
    cursor = conn.execute(
        "UPDATE produtos SET deletado = 1, atualizado_em = ? WHERE codigo_barras = ? AND deletado = 0",
        (_timestamp_atual(), codigo_barras),
    )
    conn.commit()
    return cursor.rowcount > 0


def listar_clientes():
    """Clientes ativos. "id" é o uuid do cliente (o mesmo em todas as máquinas)."""
    ensure_files()
    conn = db.get_connection()
    rows = conn.execute("SELECT uuid, nome, unidade FROM clientes WHERE deletado = 0 ORDER BY id").fetchall()
    return [{"id": row["uuid"], "nome": row["nome"], "unidade": row["unidade"]} for row in rows]


def nome_completo_cliente(cliente):
    """Nome de exibição do cliente, incluindo a unidade/localidade quando houver.

    Esse é o texto usado tanto para selecionar o cliente na saída de estoque
    quanto para filtrar por ele na visualização de estoque, garantindo que o
    mesmo cliente sempre apareça com o mesmo nome nos dois lugares.
    """
    unidade = (cliente.get("unidade") or "").strip()
    return f"{cliente['nome']} - {unidade}" if unidade else cliente["nome"]


def _chave_cliente(nome, unidade):
    return ((nome or "").strip().lower(), (unidade or "").strip().lower())


@_com_lock_sincronizacao
def adicionar_cliente(nome, unidade=""):
    """Cadastra um cliente e retorna o uuid dele."""
    ensure_files()
    conn = db.get_connection()
    novo_uuid = uuid_lib.uuid4().hex
    conn.execute(
        "INSERT INTO clientes (nome, unidade, uuid, atualizado_em) VALUES (?, ?, ?, ?)",
        (nome, unidade, novo_uuid, _timestamp_atual()),
    )
    conn.commit()
    return novo_uuid


@_com_lock_sincronizacao
def alterar_cliente(cliente_id, nome, unidade=""):
    """Altera nome e unidade do cliente com esse uuid. Retorna False se ele não
    existe mais (ex.: removido em outra máquina). Levanta ValueError se o nome
    ficar vazio ou igual ao de outro cliente ativo (com a mesma unidade).

    Os registros de entrada/saída já lançados com o cliente passam a ter o
    nome novo (ver `_renomear_cliente_nos_registros`)."""
    ensure_files()
    nome = (nome or "").strip()
    unidade = (unidade or "").strip()
    if not nome:
        raise ValueError("Informe o nome do cliente.")
    conn = db.get_connection()
    chave = _chave_cliente(nome, unidade)
    duplicado = any(
        _chave_cliente(r["nome"], r["unidade"]) == chave
        for r in conn.execute("SELECT nome, unidade FROM clientes WHERE deletado = 0 AND uuid != ?", (cliente_id,))
    )
    if duplicado:
        raise ValueError("Já existe outro cliente com esse nome e essa unidade.")
    atual = conn.execute(
        "SELECT nome, unidade FROM clientes WHERE uuid = ? AND deletado = 0", (cliente_id,)
    ).fetchone()
    if not atual:
        return False
    conn.execute(
        "UPDATE clientes SET nome = ?, unidade = ?, atualizado_em = ? WHERE uuid = ? AND deletado = 0",
        (nome, unidade, _timestamp_atual(), cliente_id),
    )
    _renomear_cliente_nos_registros(
        conn, nome_completo_cliente(dict(atual)), nome_completo_cliente({"nome": nome, "unidade": unidade}),
    )
    conn.commit()
    return True


@_com_lock_sincronizacao
def remover_cliente(cliente_id):
    """Remove o cliente com esse uuid (o "id" de `listar_clientes`)."""
    ensure_files()
    conn = db.get_connection()
    cursor = conn.execute(
        "UPDATE clientes SET deletado = 1, atualizado_em = ? WHERE uuid = ? AND deletado = 0",
        (_timestamp_atual(), cliente_id),
    )
    conn.commit()
    return cursor.rowcount > 0


def descrever_item_estoque(codigo_barras):
    """Descreve o produto identificado por um código lido na entrada/saída de estoque.

    Se o código for de uma caixa, o item descrito é a própria caixa (para que
    apareça como tal na tela), junto com os dados do produto relacionado e a
    quantidade de pacotes por caixa, usados depois para expandir a leitura em
    unidades do produto ao finalizar (ver `expandir_itens_pendentes`).
    Retorna None se o código não corresponder a nenhum produto cadastrado.
    """
    produto = buscar_produto(codigo_barras)
    if not produto:
        return None
    e_caixa = produto["e_caixa"] == "sim"
    item = {
        "codigo_barras": produto["codigo_barras"],
        "nome": produto["nome"],
        "e_caixa": e_caixa,
        "produto_relacionado_codigo": None,
        "produto_relacionado_nome": None,
        "quantidade_pacotes": None,
    }
    if e_caixa:
        relacionado = buscar_produto(produto["produto_relacionado"])
        if relacionado:
            item["produto_relacionado_codigo"] = relacionado["codigo_barras"]
            item["produto_relacionado_nome"] = relacionado["nome"]
        try:
            item["quantidade_pacotes"] = int(produto["quantidade_pacotes"])
        except (TypeError, ValueError):
            item["quantidade_pacotes"] = 0
    return item


def expandir_itens_pendentes(pendentes):
    """Converte os itens pendentes (produtos e caixas) na lista final a registrar.

    `pendentes` é um dict codigo_barras -> item (como montado nas telas de
    entrada/saída, com base em `descrever_item_estoque`). Uma caixa é expandida
    para o produto relacionado, multiplicando a quantidade de caixas lidas pela
    quantidade de pacotes por caixa; quantidades do mesmo produto final são
    somadas quando aparecem mais de uma vez (ex.: caixa + produto avulso).
    """
    agregados = {}
    for item in pendentes.values():
        if item["e_caixa"]:
            codigo = item["produto_relacionado_codigo"]
            nome = item["produto_relacionado_nome"]
            quantidade = item["quantidade"] * item["quantidade_pacotes"]
        else:
            codigo = item["codigo_barras"]
            nome = item["nome"]
            quantidade = item["quantidade"]
        registro = agregados.setdefault(codigo, {"codigo_barras": codigo, "nome": nome, "quantidade": 0})
        registro["quantidade"] += quantidade
    return list(agregados.values())


def resetar_estoque(usuario):
    """Apaga todo o histórico de entradas e saídas, mantendo produtos e clientes.

    É uma exclusão de todos os registros (ver `excluir_movimentos`), e não um
    DELETE direto: assim o reset feito em qualquer máquina chega às outras na
    sincronização, e uma secundária não traz os registros de volta. Retorna
    quantos registros foram excluídos.
    """
    movimentos = [{"tipo": m["tipo"], "uuid": m["uuid"]} for m in listar_movimentos()]
    return excluir_movimentos(movimentos, usuario)


def banco_vazio():
    """True se o banco não tem nenhum produto, cliente ou movimentação (nem
    removidos/excluídos) — o estado de uma instalação nova. Uma principal assim
    não sincroniza (ver nucleo/sync.py): o envio de uma secundária seria
    mesclado, mas a cópia completa devolvida em seguida apagaria o histórico
    dela."""
    ensure_files()
    conn = db.get_connection()
    return all(
        conn.execute(f"SELECT 1 FROM {tabela} LIMIT 1").fetchone() is None
        for tabela in ("produtos", "clientes", "entradas", "saidas", "movimentos_excluidos")
    )


@_com_lock_sincronizacao
def registrar_entrada(itens, origem_entrada, cliente, usuario):
    """itens: lista de dicts com codigo_barras, nome, quantidade.

    origem_entrada: um de ORIGENS_ENTRADA. cliente só é gravado quando a
    origem está em ORIGENS_COM_CLIENTE.
    """
    ensure_files()
    if origem_entrada not in ORIGENS_COM_CLIENTE:
        cliente = ""
    conn = db.get_connection()
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    origem = sync_config.nome_desta_maquina()
    sincronizado = 0 if sync_config.carregar()["papel"] == sync_config.PAPEL_SECUNDARIA else 1
    for item in itens:
        conn.execute(
            "INSERT INTO entradas "
            "(uuid, data_hora, codigo_barras, nome, quantidade, usuario, origem, sincronizado, "
            "origem_entrada, cliente) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (uuid_lib.uuid4().hex, agora, item["codigo_barras"], item["nome"], item["quantidade"],
             usuario, origem, sincronizado, origem_entrada, cliente),
        )
    conn.commit()


@_com_lock_sincronizacao
def registrar_saida(itens, cliente, data_entrega, usuario):
    """itens: lista de dicts com codigo_barras, nome, quantidade."""
    ensure_files()
    conn = db.get_connection()
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    origem = sync_config.nome_desta_maquina()
    sincronizado = 0 if sync_config.carregar()["papel"] == sync_config.PAPEL_SECUNDARIA else 1
    for item in itens:
        conn.execute(
            "INSERT INTO saidas "
            "(uuid, data_hora, codigo_barras, nome, quantidade, cliente, data_entrega, usuario, origem, sincronizado) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (uuid_lib.uuid4().hex, agora, item["codigo_barras"], item["nome"], item["quantidade"],
             cliente, data_entrega, usuario, origem, sincronizado),
        )
    conn.commit()


def listar_entradas():
    ensure_files()
    conn = db.get_connection()
    rows = conn.execute(
        "SELECT uuid, data_hora, codigo_barras, nome, quantidade, usuario, origem_entrada, cliente, alterado_por "
        "FROM entradas"
    ).fetchall()
    return [
        {
            "uuid": row["uuid"],
            "data_hora": row["data_hora"],
            "codigo_barras": row["codigo_barras"],
            "nome": row["nome"],
            "quantidade": str(row["quantidade"]),
            "usuario": row["usuario"],
            "origem_entrada": row["origem_entrada"],
            "cliente": row["cliente"],
            "alterado_por": row["alterado_por"],
        }
        for row in rows
    ]


def listar_saidas():
    ensure_files()
    conn = db.get_connection()
    rows = conn.execute(
        "SELECT uuid, data_hora, codigo_barras, nome, quantidade, cliente, data_entrega, usuario, alterado_por "
        "FROM saidas"
    ).fetchall()
    return [
        {
            "uuid": row["uuid"],
            "data_hora": row["data_hora"],
            "codigo_barras": row["codigo_barras"],
            "nome": row["nome"],
            "quantidade": str(row["quantidade"]),
            "cliente": row["cliente"],
            "data_entrega": row["data_entrega"],
            "usuario": row["usuario"],
            "alterado_por": row["alterado_por"],
        }
        for row in rows
    ]


def descrever_autor(usuario, alterado_por):
    """Texto da coluna Usuário: o autor original e, se o registro foi alterado
    por um administrador, o último que alterou entre colchetes ("Ana [Pedro]")."""
    return f"{usuario} [{alterado_por}]" if alterado_por else usuario


def listar_movimentos():
    """Une entradas e saídas em uma única lista, mais recente primeiro.

    "usuario" é o texto de exibição (ver `descrever_autor`); o autor original
    fica em "usuario_original" e o último admin que alterou em "alterado_por".
    """
    movimentos = []
    for item in listar_entradas():
        movimentos.append({
            "uuid": item["uuid"],
            "data_hora": item["data_hora"],
            "tipo": "entrada",
            "origem_entrada": item["origem_entrada"],
            "codigo_barras": item["codigo_barras"],
            "nome": item["nome"],
            "quantidade": item["quantidade"],
            "cliente": item["cliente"],
            "data_entrega": "",
            "usuario": descrever_autor(item["usuario"], item["alterado_por"]),
            "usuario_original": item["usuario"],
            "alterado_por": item["alterado_por"],
        })
    for item in listar_saidas():
        movimentos.append({
            "uuid": item["uuid"],
            "data_hora": item["data_hora"],
            "tipo": "saida",
            "origem_entrada": "",
            "codigo_barras": item["codigo_barras"],
            "nome": item["nome"],
            "quantidade": item["quantidade"],
            "cliente": item["cliente"],
            "data_entrega": item["data_entrega"],
            "usuario": descrever_autor(item["usuario"], item["alterado_por"]),
            "usuario_original": item["usuario"],
            "alterado_por": item["alterado_por"],
        })
    # sort é estável: registros com o mesmo data_hora mantêm a ordem do banco
    # (id), então alterar um registro não o tira da posição na lista.
    movimentos.sort(key=lambda m: m["data_hora"], reverse=True)
    return movimentos


_TABELA_POR_TIPO = {"entrada": "entradas", "saida": "saidas"}


@_com_lock_sincronizacao
def alterar_movimento(tipo, uuid, codigo_barras, nome, quantidade, cliente, data_entrega, admin):
    """Altera produto (código e nome), quantidade, cliente e, numa saída, a
    data de entrega de uma entrada/saída. Retorna True se o registro existia.

    data_hora e o autor original (`usuario`) são preservados — o registro
    continua na mesma posição da lista; `alterado_por` passa a ser `admin`
    (sobrescrevendo um admin anterior). Numa entrada, o cliente só é gravado
    se a origem for Retorno/Troca, como em `registrar_entrada`.

    Numa secundária, o registro volta a ficar pendente de envio
    (sincronizado=0) e vai no próximo push; a principal aplica a versão com
    alterado_em mais recente (ver `registrar_movimentos_recebidos`).
    """
    ensure_files()
    tabela = _TABELA_POR_TIPO[tipo]
    conn = db.get_connection()
    atual = conn.execute(f"SELECT * FROM {tabela} WHERE uuid = ?", (uuid,)).fetchone()
    if atual is None:
        return False
    if tipo == "entrada" and atual["origem_entrada"] not in ORIGENS_COM_CLIENTE:
        cliente = ""
    secundaria = sync_config.carregar()["papel"] == sync_config.PAPEL_SECUNDARIA
    sincronizado = 0 if secundaria else atual["sincronizado"]
    agora = _timestamp_atual()
    if tipo == "entrada":
        conn.execute(
            "UPDATE entradas SET codigo_barras = ?, nome = ?, quantidade = ?, cliente = ?, "
            "alterado_por = ?, alterado_em = ?, sincronizado = ? WHERE uuid = ?",
            (codigo_barras, nome, int(quantidade), cliente, admin, agora, sincronizado, uuid),
        )
    else:
        conn.execute(
            "UPDATE saidas SET codigo_barras = ?, nome = ?, quantidade = ?, cliente = ?, data_entrega = ?, "
            "alterado_por = ?, alterado_em = ?, sincronizado = ? WHERE uuid = ?",
            (codigo_barras, nome, int(quantidade), cliente, data_entrega, admin, agora, sincronizado, uuid),
        )
    conn.commit()
    return True


@_com_lock_sincronizacao
def excluir_movimentos(movimentos, usuario):
    """Exclui entradas/saídas do estoque. `movimentos` é uma lista de dicts com
    "tipo" ("entrada"/"saida") e "uuid". Retorna quantas foram excluídas.

    Além de apagar a linha, registra o uuid em movimentos_excluidos (ver
    `db._migrar_v4_para_v5`): numa secundária fica pendente de envio à
    principal (`movimentos_pendentes`), para a exclusão não ser desfeita no
    próximo sync.
    """
    ensure_files()
    conn = db.get_connection()
    agora = _timestamp_atual()
    sincronizado = 0 if sync_config.carregar()["papel"] == sync_config.PAPEL_SECUNDARIA else 1
    excluidos = 0
    for mov in movimentos:
        tabela = _TABELA_POR_TIPO[mov["tipo"]]
        cursor = conn.execute(f"DELETE FROM {tabela} WHERE uuid = ?", (mov["uuid"],))
        excluidos += cursor.rowcount
        conn.execute(
            "INSERT OR REPLACE INTO movimentos_excluidos (uuid, tipo, excluido_em, usuario, sincronizado) "
            "VALUES (?, ?, ?, ?, ?)",
            (mov["uuid"], mov["tipo"], agora, usuario, sincronizado),
        )
    conn.commit()
    return excluidos


def calcular_quantidades_reais():
    """Quantidade atual em estoque por produto: soma das entradas menos soma das saídas.

    Só entram os produtos cadastrados hoje (ativos e que não são caixas — as
    caixas viram pacotes do produto relacionado ao serem lançadas), com o nome
    do cadastro. Registros antigos de um produto removido não aparecem, nem
    quando o código dele foi reaproveitado para outro produto (ex.: um "TESTE"
    lançado com o código que depois virou uma caixa).
    """
    produtos = {p["codigo_barras"]: p for p in listar_produtos() if p["e_caixa"] != "sim"}
    saldo = {}
    for itens, sinal in ((listar_entradas(), 1), (listar_saidas(), -1)):
        for item in itens:
            codigo = item["codigo_barras"]
            if codigo in produtos:
                saldo[codigo] = saldo.get(codigo, 0) + sinal * int(item["quantidade"])
    resultado = [
        {"codigo_barras": codigo, "nome": produtos[codigo]["nome"], "quantidade": quantidade}
        for codigo, quantidade in saldo.items()
    ]
    resultado.sort(key=lambda r: r["nome"].lower())
    return resultado


# --- Protocolo de sincronização entre máquinas (ver nucleo/sync.py) ---------

def _produto_row_to_sync_dict(row):
    return {
        "codigo_barras": row["codigo_barras"],
        "nome": row["nome"],
        "valor": row["valor"],
        "unidade_medida": row["unidade_medida"],
        "e_caixa": row["e_caixa"],
        "quantidade_pacotes": row["quantidade_pacotes"],
        "produto_relacionado": row["produto_relacionado"],
        "atualizado_em": row["atualizado_em"],
        "deletado": row["deletado"],
    }


def _cliente_row_to_sync_dict(row):
    return {
        "uuid": row["uuid"],
        "nome": row["nome"],
        "unidade": row["unidade"],
        "atualizado_em": row["atualizado_em"],
        "deletado": row["deletado"],
    }


def _entrada_row_to_sync_dict(row):
    return {
        "uuid": row["uuid"],
        "data_hora": row["data_hora"],
        "codigo_barras": row["codigo_barras"],
        "nome": row["nome"],
        "quantidade": row["quantidade"],
        "usuario": row["usuario"],
        "origem": row["origem"],
        "origem_entrada": row["origem_entrada"],
        "cliente": row["cliente"],
        "alterado_por": row["alterado_por"],
        "alterado_em": row["alterado_em"],
    }


def _saida_row_to_sync_dict(row):
    return {
        "uuid": row["uuid"],
        "data_hora": row["data_hora"],
        "codigo_barras": row["codigo_barras"],
        "nome": row["nome"],
        "quantidade": row["quantidade"],
        "cliente": row["cliente"],
        "data_entrega": row["data_entrega"],
        "usuario": row["usuario"],
        "origem": row["origem"],
        "alterado_por": row["alterado_por"],
        "alterado_em": row["alterado_em"],
    }


def _usuario_row_to_sync_dict(row):
    return {
        "usuario": row["usuario"],
        "senha_hash": row["senha_hash"],
        "salt": row["salt"],
        "admin": row["admin"],
        "gerenciador": row["gerenciador"],
        "atualizado_em": row["atualizado_em"],
        "deletado": row["deletado"],
    }


def dados_para_sincronizacao():
    """Todo o conteúdo do banco no formato do protocolo de sincronização (lado principal, GET /sync/full).

    Usuarios, produtos e clientes incluem removidos (deletado=1) e o timestamp
    de atualização — a secundária substitui suas tabelas inteiras por este
    retorno (ver `aplicar_dados_sincronizados`), e precisa desses dois campos
    para poder reenviar esse mesmo estado num push futuro (ver
    `movimentos_pendentes` e `mesclar_usuarios`/`mesclar_produtos`/`mesclar_clientes`).
    """
    ensure_files()
    conn = db.get_connection()
    return {
        "produtos": [_produto_row_to_sync_dict(r) for r in conn.execute("SELECT * FROM produtos")],
        "clientes": [_cliente_row_to_sync_dict(r) for r in conn.execute("SELECT * FROM clientes ORDER BY id")],
        "usuarios": [_usuario_row_to_sync_dict(r) for r in conn.execute("SELECT * FROM usuarios")],
        "entradas": [_entrada_row_to_sync_dict(r) for r in conn.execute("SELECT * FROM entradas")],
        "saidas": [_saida_row_to_sync_dict(r) for r in conn.execute("SELECT * FROM saidas")],
    }


def movimentos_pendentes():
    """Entradas/saídas criadas localmente ainda não enviadas à principal, e o
    estado local completo de usuarios (lado secundária, antes do POST /sync/push).

    Usuarios vai inteiro (não só os "pendentes") porque a tabela é pequena e
    mutável (criar/editar/remover, não só inserir) — a principal mescla essa
    lista com a dela mantendo, por usuário, a versão com atualizado_em mais
    recente (ver `mesclar_usuarios`). É assim que um usuário cadastrado numa
    secundária deixa de ser apagado no sync seguinte.

    Exclusões de entradas/saídas feitas localmente por um administrador vão
    em "exclusoes" (ver `excluir_movimentos` e `aplicar_exclusoes_recebidas`).
    Alterações feitas por um administrador vão junto com as entradas/saídas
    pendentes: `alterar_movimento` marca o registro como não sincronizado.

    Produtos e clientes também vão inteiros, pelo mesmo motivo dos usuarios:
    gerenciadores cadastram e removem em qualquer máquina.
    """
    ensure_files()
    conn = db.get_connection()
    return {
        "entradas": [
            _entrada_row_to_sync_dict(r) for r in conn.execute("SELECT * FROM entradas WHERE sincronizado = 0")
        ],
        "saidas": [
            _saida_row_to_sync_dict(r) for r in conn.execute("SELECT * FROM saidas WHERE sincronizado = 0")
        ],
        "usuarios": [_usuario_row_to_sync_dict(r) for r in conn.execute("SELECT * FROM usuarios")],
        "produtos": [_produto_row_to_sync_dict(r) for r in conn.execute("SELECT * FROM produtos")],
        "clientes": [_cliente_row_to_sync_dict(r) for r in conn.execute("SELECT * FROM clientes ORDER BY id")],
        "exclusoes": [
            {"uuid": r["uuid"], "tipo": r["tipo"], "excluido_em": r["excluido_em"], "usuario": r["usuario"]}
            for r in conn.execute("SELECT * FROM movimentos_excluidos WHERE sincronizado = 0")
        ],
    }


def aplicar_exclusoes_recebidas(exclusoes):
    """Aplica exclusões de entradas/saídas feitas numa máquina secundária (lado
    principal, POST /sync/push). Idempotente, como `registrar_movimentos_recebidos`."""
    ensure_files()
    conn = db.get_connection()
    for item in exclusoes:
        tabela = _TABELA_POR_TIPO.get(item.get("tipo"))
        if not tabela or not item.get("uuid"):
            continue
        conn.execute(f"DELETE FROM {tabela} WHERE uuid = ?", (item["uuid"],))
        conn.execute(
            "INSERT OR IGNORE INTO movimentos_excluidos (uuid, tipo, excluido_em, usuario, sincronizado) "
            "VALUES (?, ?, ?, ?, 1)",
            (item["uuid"], item["tipo"], item.get("excluido_em") or _timestamp_atual(), item.get("usuario") or ""),
        )
    conn.commit()


def mesclar_usuarios(usuarios_recebidos):
    """Mescla usuarios recebidos no push de uma máquina secundária (lado
    principal, POST /sync/push).

    Para cada usuário recebido, mantém a versão com atualizado_em mais
    recente entre a local e a recebida (last-write-wins por usuário,
    comparado por nome normalizado). Cobre criação, edição e remoção
    (soft-delete) feitas na secundária — a versão mesclada resultante é o que
    a principal devolve depois em GET /sync/full, propagando para as demais
    máquinas no sync delas.
    """
    ensure_files()
    conn = db.get_connection()
    for item in usuarios_recebidos:
        nome_norm = (item.get("usuario") or "").strip().lower()
        if not nome_norm:
            continue
        atual = conn.execute(
            "SELECT usuario, atualizado_em FROM usuarios WHERE lower(usuario) = ?", (nome_norm,)
        ).fetchone()
        if atual and (atual["atualizado_em"] or "") >= (item.get("atualizado_em") or ""):
            continue
        if atual:
            conn.execute("DELETE FROM usuarios WHERE usuario = ?", (atual["usuario"],))
        conn.execute(
            "INSERT INTO usuarios (usuario, senha_hash, salt, admin, gerenciador, atualizado_em, deletado) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                item["usuario"], item["senha_hash"], item["salt"], 1 if item.get("admin") else 0,
                1 if item.get("gerenciador") else 0, item.get("atualizado_em") or "",
                1 if item.get("deletado") else 0,
            ),
        )
    conn.commit()


def _mais_recente(recebido, atual):
    """True se a versão recebida deve substituir a local (last-write-wins)."""
    return (recebido.get("atualizado_em") or "") > (atual["atualizado_em"] or "")


def mesclar_produtos(produtos_recebidos):
    """Mescla produtos recebidos no push de uma secundária (lado principal),
    mantendo por código de barras a versão com atualizado_em mais recente —
    cobre cadastro e remoção (soft-delete) feitos por gerenciadores em
    qualquer máquina. Uma caixa pode chegar antes do produto relacionado,
    então as chaves estrangeiras ficam desligadas durante a mescla."""
    ensure_files()
    conn = db.get_connection()
    conn.commit()  # PRAGMA foreign_keys não tem efeito dentro de uma transação
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        for item in produtos_recebidos:
            codigo = item.get("codigo_barras")
            if not codigo:
                continue
            atual = conn.execute(
                "SELECT nome, atualizado_em, deletado FROM produtos WHERE codigo_barras = ?", (codigo,)
            ).fetchone()
            if atual and not _mais_recente(item, atual):
                continue
            if atual and not atual["deletado"] and not item.get("deletado"):
                # Renomeado em outra máquina (não um código reaproveitado depois de removido).
                _renomear_produto_nos_registros(conn, codigo, atual["nome"], item["nome"])
            conn.execute(
                "INSERT OR REPLACE INTO produtos (codigo_barras, nome, valor, unidade_medida, e_caixa, "
                "quantidade_pacotes, produto_relacionado, atualizado_em, deletado) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (codigo, item["nome"], item.get("valor") or 0, item.get("unidade_medida") or "g",
                 1 if item.get("e_caixa") else 0, item.get("quantidade_pacotes"), item.get("produto_relacionado"),
                 item.get("atualizado_em") or "", 1 if item.get("deletado") else 0),
            )
        conn.commit()
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def mesclar_clientes(clientes_recebidos):
    """Mescla clientes recebidos no push de uma secundária (lado principal),
    por uuid, mantendo a versão com atualizado_em mais recente.

    Um cliente novo com o mesmo nome e unidade de um cliente ativo já
    existente (ex.: o mesmo cliente cadastrado em duas máquinas antes de
    sincronizarem) não é duplicado: fica valendo o que já estava aqui, e a
    secundária recebe esse no GET /sync/full seguinte."""
    ensure_files()
    conn = db.get_connection()
    for item in clientes_recebidos:
        uuid = item.get("uuid")
        if not uuid or not (item.get("nome") or "").strip():
            continue
        atual = conn.execute(
            "SELECT nome, unidade, atualizado_em, deletado FROM clientes WHERE uuid = ?", (uuid,)
        ).fetchone()
        if atual:
            if _mais_recente(item, atual):
                if not atual["deletado"] and not item.get("deletado"):
                    _renomear_cliente_nos_registros(
                        conn, nome_completo_cliente(dict(atual)),
                        nome_completo_cliente({"nome": item["nome"], "unidade": item.get("unidade") or ""}),
                    )
                conn.execute(
                    "UPDATE clientes SET nome = ?, unidade = ?, atualizado_em = ?, deletado = ? WHERE uuid = ?",
                    (item["nome"], item.get("unidade") or "", item.get("atualizado_em") or "",
                     1 if item.get("deletado") else 0, uuid),
                )
            continue
        if item.get("deletado"):
            continue  # removido antes de chegar aqui: nada a fazer
        chave = _chave_cliente(item["nome"], item.get("unidade"))
        duplicado = any(
            _chave_cliente(r["nome"], r["unidade"]) == chave
            for r in conn.execute("SELECT nome, unidade FROM clientes WHERE deletado = 0")
        )
        if duplicado:
            continue
        conn.execute(
            "INSERT INTO clientes (nome, unidade, uuid, atualizado_em, deletado) VALUES (?, ?, ?, ?, 0)",
            (item["nome"], item.get("unidade") or "", uuid, item.get("atualizado_em") or ""),
        )
    conn.commit()


def registrar_movimentos_recebidos(entradas, saidas):
    """Insere movimentações recebidas de uma máquina secundária (lado principal, POST /sync/push).

    Idempotente: uma movimentação com um uuid já conhecido é ignorada — a
    máquina secundária reenvia tudo que ainda não confirmou como recebido,
    então o mesmo lote pode chegar mais de uma vez (ex.: se a conexão cair
    depois do envio mas antes da secundária terminar de processar a resposta).
    Uma movimentação já excluída por um administrador também é ignorada, para
    que um reenvio desses não traga de volta um registro excluído.

    Um uuid já conhecido que chega com alterado_em mais recente que o local é
    uma alteração feita por um administrador na secundária: os campos
    alteráveis (ver `alterar_movimento`) são atualizados no lugar (UPDATE, não
    DELETE+INSERT), preservando o id e, com ele, a posição na lista. Entre duas
    alterações do mesmo registro, vale a mais recente.
    """
    ensure_files()
    conn = db.get_connection()
    excluidos = {r["uuid"] for r in conn.execute("SELECT uuid FROM movimentos_excluidos")}
    entradas = [item for item in entradas if item["uuid"] not in excluidos]
    saidas = [item for item in saidas if item["uuid"] not in excluidos]
    antes_entradas = conn.execute("SELECT COUNT(*) FROM entradas").fetchone()[0]
    antes_saidas = conn.execute("SELECT COUNT(*) FROM saidas").fetchone()[0]
    for item in entradas:
        conn.execute(
            "INSERT OR IGNORE INTO entradas "
            "(uuid, data_hora, codigo_barras, nome, quantidade, usuario, origem, sincronizado, "
            "origem_entrada, cliente, alterado_por, alterado_em) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)",
            (item["uuid"], item["data_hora"], item["codigo_barras"], item["nome"],
             int(item["quantidade"]), item["usuario"], item.get("origem", ""),
             item.get("origem_entrada", ""), item.get("cliente", ""),
             item.get("alterado_por", ""), item.get("alterado_em", "")),
        )
        conn.execute(
            "UPDATE entradas SET codigo_barras = ?, nome = ?, quantidade = ?, cliente = ?, "
            "alterado_por = ?, alterado_em = ? WHERE uuid = ? AND alterado_em < ?",
            (item["codigo_barras"], item["nome"], int(item["quantidade"]), item.get("cliente", ""),
             item.get("alterado_por", ""), item.get("alterado_em", ""), item["uuid"], item.get("alterado_em", "")),
        )
    for item in saidas:
        conn.execute(
            "INSERT OR IGNORE INTO saidas "
            "(uuid, data_hora, codigo_barras, nome, quantidade, cliente, data_entrega, usuario, origem, sincronizado, "
            "alterado_por, alterado_em) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (item["uuid"], item["data_hora"], item["codigo_barras"], item["nome"], int(item["quantidade"]),
             item.get("cliente", ""), item.get("data_entrega", ""), item["usuario"], item.get("origem", ""),
             item.get("alterado_por", ""), item.get("alterado_em", "")),
        )
        conn.execute(
            "UPDATE saidas SET codigo_barras = ?, nome = ?, quantidade = ?, cliente = ?, data_entrega = ?, "
            "alterado_por = ?, alterado_em = ? WHERE uuid = ? AND alterado_em < ?",
            (item["codigo_barras"], item["nome"], int(item["quantidade"]), item.get("cliente", ""),
             item.get("data_entrega", ""), item.get("alterado_por", ""), item.get("alterado_em", ""),
             item["uuid"], item.get("alterado_em", "")),
        )
    conn.commit()
    depois_entradas = conn.execute("SELECT COUNT(*) FROM entradas").fetchone()[0]
    depois_saidas = conn.execute("SELECT COUNT(*) FROM saidas").fetchone()[0]
    return {
        "entradas_recebidas": depois_entradas - antes_entradas,
        "saidas_recebidas": depois_saidas - antes_saidas,
    }


def aplicar_dados_sincronizados(dados):
    """Substitui produtos/clientes/usuarios/entradas/saidas locais pelos dados vindos da máquina
    principal (lado secundária, depois do GET /sync/full).

    A substituição é total nas 5 tabelas. Isso só é seguro porque é sempre
    chamada depois que `movimentos_pendentes()` já foi enviado com sucesso à
    principal (ver `sync.sincronizar`): tudo que existia só localmente já está
    representado no retorno da principal, então não há risco de perder
    movimentações criadas nesta máquina.
    """
    ensure_files()
    conn = db.get_connection()
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("DELETE FROM produtos")
        for p in dados.get("produtos", []):
            conn.execute(
                "INSERT INTO produtos "
                "(codigo_barras, nome, valor, unidade_medida, e_caixa, quantidade_pacotes, produto_relacionado, "
                "atualizado_em, deletado) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (p["codigo_barras"], p["nome"], p["valor"], p["unidade_medida"], p["e_caixa"],
                 p["quantidade_pacotes"], p["produto_relacionado"], p.get("atualizado_em") or "",
                 1 if p.get("deletado") else 0),
            )

        conn.execute("DELETE FROM clientes")
        for c in dados.get("clientes", []):
            conn.execute(
                "INSERT INTO clientes (nome, unidade, uuid, atualizado_em, deletado) VALUES (?, ?, ?, ?, ?)",
                (c["nome"], c["unidade"], c["uuid"], c.get("atualizado_em") or "", 1 if c.get("deletado") else 0),
            )

        conn.execute("DELETE FROM usuarios")
        for u in dados.get("usuarios", []):
            conn.execute(
                "INSERT INTO usuarios (usuario, senha_hash, salt, admin, gerenciador, atualizado_em, deletado) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    u["usuario"], u["senha_hash"], u["salt"], 1 if u.get("admin") else 0,
                    1 if u.get("gerenciador") else 0, u.get("atualizado_em") or "", 1 if u.get("deletado") else 0,
                ),
            )

        conn.execute("DELETE FROM entradas")
        for e in dados.get("entradas", []):
            conn.execute(
                "INSERT INTO entradas "
                "(uuid, data_hora, codigo_barras, nome, quantidade, usuario, origem, sincronizado, "
                "origem_entrada, cliente, alterado_por, alterado_em) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)",
                (e["uuid"], e["data_hora"], e["codigo_barras"], e["nome"], e["quantidade"], e["usuario"],
                 e.get("origem", ""), e.get("origem_entrada", ""), e.get("cliente", ""),
                 e.get("alterado_por", ""), e.get("alterado_em", "")),
            )

        conn.execute("DELETE FROM saidas")
        for s in dados.get("saidas", []):
            conn.execute(
                "INSERT INTO saidas "
                "(uuid, data_hora, codigo_barras, nome, quantidade, cliente, data_entrega, usuario, origem, sincronizado, "
                "alterado_por, alterado_em) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
                (s["uuid"], s["data_hora"], s["codigo_barras"], s["nome"], s["quantidade"], s["cliente"],
                 s["data_entrega"], s["usuario"], s.get("origem", ""),
                 s.get("alterado_por", ""), s.get("alterado_em", "")),
            )

        # As exclusões pendentes já foram enviadas no push que precede esta chamada.
        conn.execute("UPDATE movimentos_excluidos SET sincronizado = 1 WHERE sincronizado = 0")

        conn.commit()
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
