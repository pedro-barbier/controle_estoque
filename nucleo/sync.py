"""Sincronização de dados entre máquinas na rede local (wifi).

A máquina "principal" roda um pequeno servidor HTTP (só biblioteca padrão,
sem dependências novas) que expõe o banco inteiro para leitura e recebe
movimentações novas criadas nas demais máquinas. As máquinas "secundárias"
falam com esse servidor pelo IP da principal na rede local.

Feito assim (servidor HTTP) em vez de apontar todas as máquinas para o mesmo
arquivo estoque.db numa pasta de rede compartilhada porque SQLite não garante
funcionamento correto sobre compartilhamento de rede (SMB) — o lock de
arquivo pela rede é uma fonte conhecida de corrupção de banco quando um
processo escreve enquanto outros leem, que é exatamente esse cenário.

Pensado para uma rede local confiável (wifi da loja); não há autenticação
entre as máquinas nem HTTPS.
"""

import hmac
import json
import logging
import os
import socket
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from nucleo import db, storage, sync_config

TIMEOUT_SEGUNDOS = 5

# Versão do protocolo de sincronização. Muda quando o que trafega muda de
# formato ou de significado (v2 trouxe cargos, produtos/clientes nos dois
# sentidos e alterações de registro; v3, a principal renomear os registros
# quando um cliente ou produto é renomeado): máquinas em versões diferentes se
# recusam a sincronizar, em vez de uma descartar ou desfazer em silêncio o que
# não entende.
PROTOCOLO_VERSAO = 3
CABECALHO_PROTOCOLO = "X-Controle-Estoque-Protocolo"
CABECALHO_CHAVE = "X-Controle-Estoque-Chave"

# Lado principal: recusa sincronizar enquanto o banco estiver vazio (ver
# `storage.banco_vazio`). O servidor libera com --permitir-banco-vazio.
PERMITIR_BANCO_VAZIO = False
INTERVALO_SYNC_AUTOMATICO_SEGUNDOS = 5 * 60

# Logs do lado principal. O servidor (servidor/__main__.py) mostra no terminal;
# a versão gráfica não configura logging, então nada aparece por lá.
log = logging.getLogger("controle_estoque.sync")

ARQUIVO_ULTIMOS_CONTATOS = "ultimas_sincronizacoes.json"

_servidor = None
_lock_contatos = threading.Lock()
_parar_sync_periodico = threading.Event()
_ultimo_resultado = {"quando": None, "ok": None, "mensagem": ""}


class ErroSincronizacao(Exception):
    """Levantado quando não foi possível falar com a máquina principal."""


# --- Lado principal: servidor -------------------------------------------

class _SyncHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # silencia o log padrão do http.server; o que interessa vai para `log`

    def _ip_cliente(self):
        return self.client_address[0] if self.client_address else "?"

    def _responder_json(self, status, dados):
        corpo = json.dumps(dados).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def _recusar_se_preciso(self):
        """Confere versão, chave de acesso e banco vazio antes de sincronizar.
        Responde com o erro e retorna True se a requisição foi recusada."""
        versao = self.headers.get(CABECALHO_PROTOCOLO, "")
        if versao != str(PROTOCOLO_VERSAO):
            log.warning("Recusada sincronização de %s: versão %s do programa (aqui: %s).",
                        self._ip_cliente(), versao or "antiga", PROTOCOLO_VERSAO)
            self._responder_json(426, {"erro": (
                "Esta máquina está numa versão do programa diferente da máquina principal. "
                "Atualize o programa em todas as máquinas."
            )})
            return True
        chave = sync_config.carregar()["chave"]
        if chave and not hmac.compare_digest(self.headers.get(CABECALHO_CHAVE, ""), chave):
            log.warning("Recusada sincronização de %s: chave de acesso incorreta.", self._ip_cliente())
            self._responder_json(401, {"erro": (
                "Chave de acesso incorreta. Confira a chave em Configurar Sincronização "
                "(no servidor, ela aparece com: python -m servidor chave)."
            )})
            return True
        if not PERMITIR_BANCO_VAZIO and storage.banco_vazio():
            log.warning("Recusada sincronização de %s: o banco da principal está vazio.", self._ip_cliente())
            self._responder_json(409, {"erro": (
                "A máquina principal está com o banco de dados vazio. Para não apagar os dados das "
                "outras máquinas, ela não sincroniza assim: copie para ela o estoque.db da principal "
                "anterior (ver docs/DEPLOY-servidor.md)."
            )})
            return True
        return False

    def do_GET(self):
        if self.path == "/sync/versao":
            self._responder_json(200, {"protocolo": PROTOCOLO_VERSAO})
            return
        if self.path != "/sync/full":
            self._responder_json(404, {"erro": "não encontrado"})
            return
        if self._recusar_se_preciso():
            return
        try:
            dados = storage.dados_para_sincronizacao()
        except Exception:
            log.exception("Erro ao montar os dados para %s", self._ip_cliente())
            self._responder_json(500, {"erro": "erro interno na máquina principal"})
            return
        self._responder_json(200, dados)

    def do_POST(self):
        if self.path != "/sync/push":
            self._responder_json(404, {"erro": "não encontrado"})
            return
        if self._recusar_se_preciso():
            return
        tamanho = int(self.headers.get("Content-Length", 0) or 0)
        corpo = self.rfile.read(tamanho) if tamanho else b"{}"
        try:
            dados = json.loads(corpo.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            log.warning("Envio inválido recebido de %s", self._ip_cliente())
            self._responder_json(400, {"erro": "corpo inválido"})
            return
        maquina = str(dados.get("maquina") or "").strip() or self._ip_cliente()
        try:
            storage.mesclar_usuarios(dados.get("usuarios", []))
            storage.mesclar_produtos(dados.get("produtos", []))
            storage.mesclar_clientes(dados.get("clientes", []))
            storage.aplicar_exclusoes_recebidas(dados.get("exclusoes", []))
            resultado = storage.registrar_movimentos_recebidos(dados.get("entradas", []), dados.get("saidas", []))
        except Exception:
            log.exception("Erro ao aplicar a sincronização de %s (%s)", maquina, self._ip_cliente())
            self._responder_json(500, {"erro": "erro interno na máquina principal"})
            return
        log.info(
            "Sincronização de %s (%s): %d entrada(s) nova(s), %d saída(s) nova(s), %d exclusão(ões).",
            maquina, self._ip_cliente(), resultado["entradas_recebidas"], resultado["saidas_recebidas"],
            len(dados.get("exclusoes", [])),
        )
        _registrar_contato(maquina, self._ip_cliente())
        self._responder_json(200, resultado)


def _caminho_ultimos_contatos():
    return os.path.join(db.DATA_DIR, ARQUIVO_ULTIMOS_CONTATOS)


def _registrar_contato(maquina, ip):
    """Guarda quando cada máquina sincronizou pela última vez (mostrado em
    `python -m servidor status`). Falhar aqui nunca derruba a sincronização."""
    with _lock_contatos:
        contatos = ultimos_contatos()
        contatos[maquina] = {"ip": ip, "quando": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        try:
            with open(_caminho_ultimos_contatos(), "w", encoding="utf-8") as f:
                json.dump(contatos, f, ensure_ascii=False, indent=2)
        except OSError:
            log.warning("Não foi possível gravar %s", _caminho_ultimos_contatos())


def ultimos_contatos():
    """dict nome da máquina -> {"ip", "quando"} da última sincronização recebida."""
    try:
        with open(_caminho_ultimos_contatos(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


class _ServidorSync(ThreadingHTTPServer):
    # O http.server liga SO_REUSEADDR, e no Windows essa opção deixa um
    # segundo processo abrir a mesma porta sem erro — duas principais no ar,
    # cada uma recebendo parte das sincronizações. No Linux ela só permite
    # reabrir a porta logo após reiniciar, que é o que se quer.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True


def iniciar_servidor(porta):
    """Inicia o servidor de sincronização em background. Chamar só na máquina principal."""
    global _servidor
    if _servidor is not None:
        return
    _servidor = _ServidorSync(("0.0.0.0", porta), _SyncHandler)
    threading.Thread(target=_servidor.serve_forever, daemon=True).start()


def parar_servidor():
    global _servidor
    if _servidor is None:
        return
    _servidor.shutdown()
    _servidor.server_close()
    _servidor = None


def obter_ip_local():
    """Melhor esforço para descobrir o IP desta máquina na rede local (exibido na tela de configuração)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "desconhecido"
    finally:
        s.close()


# --- Lado secundária: cliente --------------------------------------------

def _requisicao_json(url, dados=None, chave=""):
    corpo = json.dumps(dados).encode("utf-8") if dados is not None else None
    headers = {CABECALHO_PROTOCOLO: str(PROTOCOLO_VERSAO), CABECALHO_CHAVE: chave or ""}
    if corpo is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = Request(url, data=corpo, method="POST" if corpo is not None else "GET", headers=headers)
    try:
        with urlopen(req, timeout=TIMEOUT_SEGUNDOS) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        # A principal explica no corpo por que recusou (versão, chave, banco vazio).
        try:
            mensagem = json.loads(exc.read().decode("utf-8")).get("erro")
        except (ValueError, UnicodeDecodeError, OSError, AttributeError):
            mensagem = None
        finally:
            exc.close()
        raise ErroSincronizacao(mensagem or f"A máquina principal recusou a sincronização ({exc}).") from exc
    except (URLError, TimeoutError, ConnectionError, OSError) as exc:
        raise ErroSincronizacao(f"Não foi possível conectar à máquina principal ({exc}).") from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise ErroSincronizacao("Resposta inválida da máquina principal.") from exc


def _conferir_versao(base):
    """Antes de enviar qualquer coisa: uma principal em outra versão aceitaria
    o envio e descartaria o que não conhece, então nem chega a recebê-lo."""
    try:
        resposta = _requisicao_json(f"{base}/sync/versao")
    except ErroSincronizacao as exc:
        if isinstance(exc.__cause__, HTTPError) and exc.__cause__.code == 404:
            raise ErroSincronizacao(
                "A máquina principal está com uma versão antiga do programa. Atualize-a antes de sincronizar."
            ) from exc
        raise
    if resposta.get("protocolo") != PROTOCOLO_VERSAO:
        raise ErroSincronizacao(
            "A máquina principal está numa versão do programa diferente desta. "
            "Atualize o programa em todas as máquinas."
        )


def sincronizar(ip, porta, chave=None):
    """Envia as movimentações locais pendentes e busca os dados atualizados da máquina principal.

    `chave` é a chave de acesso combinada com a principal (padrão: a da
    configuração desta máquina).

    Levanta ErroSincronizacao se a principal estiver inacessível — nesse caso
    os dados locais não são alterados (o app continua funcionando offline com
    o que já tinha). Retorna um resumo do resultado em caso de sucesso.
    """
    if not ip:
        raise ErroSincronizacao("Nenhum IP de máquina principal configurado.")
    base = f"http://{ip}:{porta}"
    if chave is None:
        chave = sync_config.carregar()["chave"]
    _conferir_versao(base)
    with storage.lock_sincronizacao:
        pendentes = storage.movimentos_pendentes()
        pendentes["maquina"] = sync_config.nome_desta_maquina()
        envio = _requisicao_json(f"{base}/sync/push", dados=pendentes, chave=chave)
        dados_completos = _requisicao_json(f"{base}/sync/full", chave=chave)
        storage.aplicar_dados_sincronizados(dados_completos)
    return {
        "entradas_enviadas": envio.get("entradas_recebidas", 0),
        "saidas_enviadas": envio.get("saidas_recebidas", 0),
        "total_produtos": len(dados_completos.get("produtos", [])),
        "total_entradas": len(dados_completos.get("entradas", [])),
        "total_saidas": len(dados_completos.get("saidas", [])),
    }


def status_atual():
    return dict(_ultimo_resultado)


def sincronizar_e_registrar(ip, porta):
    """Como `sincronizar`, mas também guarda o resultado (para exibir na tela principal)."""
    try:
        resumo = sincronizar(ip, porta)
        _ultimo_resultado.update(quando=datetime.now(), ok=True, mensagem="Sincronizado com sucesso.")
        return resumo
    except ErroSincronizacao as exc:
        _ultimo_resultado.update(quando=datetime.now(), ok=False, mensagem=str(exc))
        raise


def sincronizar_conforme_config():
    """Sincroniza com a principal se esta máquina for secundária; falhas são
    engolidas (ficam em `status_atual`, exibido no menu principal)."""
    config = sync_config.carregar()
    if config["papel"] != sync_config.PAPEL_SECUNDARIA:
        return
    try:
        sincronizar_e_registrar(config["principal_ip"], config["principal_porta"])
    except ErroSincronizacao:
        pass


_sync_pedido = threading.Event()
_sync_em_andamento = threading.Lock()


def sincronizar_em_segundo_plano():
    """Como `sincronizar_conforme_config`, numa thread, sem travar a janela.

    Chamado logo após cada gravação (entrada, saída, alteração, cadastro...),
    para a principal receber os dados na hora. Pedidos feitos enquanto uma
    sincronização está em andamento viram uma única rodada extra no fim dela,
    em vez de uma thread por gravação."""
    _sync_pedido.set()
    if not _sync_em_andamento.acquire(blocking=False):
        return  # a thread em andamento faz mais uma rodada

    def _rodar():
        while True:
            try:
                while _sync_pedido.is_set():
                    _sync_pedido.clear()
                    sincronizar_conforme_config()
            finally:
                _sync_em_andamento.release()
            # Um pedido pode ter chegado entre o último is_set() e o release().
            if not _sync_pedido.is_set() or not _sync_em_andamento.acquire(blocking=False):
                return

    threading.Thread(target=_rodar, daemon=True).start()


def iniciar_sync_periodico(intervalo=INTERVALO_SYNC_AUTOMATICO_SEGUNDOS):
    """Numa secundária, sincroniza sozinho a cada `intervalo` segundos enquanto
    o programa estiver rodando (com a janela aberta ou só na bandeja). A
    config é relida a cada rodada, então não faz nada fora da secundária."""
    _parar_sync_periodico.clear()

    def _loop():
        while not _parar_sync_periodico.wait(intervalo):
            sincronizar_conforme_config()

    threading.Thread(target=_loop, daemon=True).start()


def parar_sync_periodico():
    _parar_sync_periodico.set()
