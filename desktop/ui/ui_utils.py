"""Pequenos utilitários de UI reaproveitados entre telas."""

import time
import tkinter as tk
import unicodedata


def manter_foco(entry, condicao=None):
    """Faz `entry` recuperar o foco automaticamente sempre que perdê-lo.

    Pensado para o campo de código de barras nas telas de estoque: como o
    leitor de código digita rápido e finaliza simulando Enter, se o foco
    ficar em outro widget (ex.: a lista, depois de um duplo clique para
    editar quantidade, ou um clique acidental fora do campo) a leitura
    seguinte pode acionar o widget errado (ex.: finalizar o lançamento sem
    querer). `condicao`, quando informada, só permite recuperar o foco se
    retornar True (ex.: checar se essa é a tela/etapa atualmente visível).
    """
    def _ao_perder_foco(event=None):
        def _tentar():
            if condicao is not None and not condicao():
                return
            foco_atual = entry.focus_get()
            if foco_atual is not None and foco_atual.winfo_toplevel() != entry.winfo_toplevel():
                return  # uma janela modal (ex.: diálogo de quantidade) está aberta
            try:
                entry.focus_set()
            except tk.TclError:
                pass
        entry.after(50, _tentar)
    entry.bind("<FocusOut>", _ao_perder_foco)


def ajustar_largura_pelo_conteudo(combo, minimo, maximo):
    """Redimensiona `combo` (campo fechado e lista suspensa, que usam a mesma
    largura no ttk) para caber o maior valor atual, respeitando um mínimo e um
    máximo — evita que nomes longos (ex.: cliente + unidade) fiquem cortados,
    sem estourar o layout quando a combobox divide a linha com outros campos."""
    maior = max((len(v) for v in combo.cget("values")), default=0)
    combo.configure(width=max(minimo, min(maior + 2, maximo)))


def normalizar_busca(texto):
    """Minúsculas e sem acentos, para "cafe" achar "Café"."""
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()


# Teclas digitadas com até este intervalo (segundos) entre elas formam um único
# texto de busca; depois de uma pausa maior, a próxima tecla começa outro.
TEMPO_LIMITE_BUSCA = 1.2

# Espera (ms) depois da última tecla antes de avisar a tela da nova seleção
# (<<ComboboxSelected>>): numa tela como Visualizar Estoque, cada aviso refaz o
# filtro sobre todos os registros, e não precisa acontecer a cada letra.
ATRASO_AVISO_SELECAO_MS = 400


def habilitar_busca_por_letra(combo, tempo_limite=TEMPO_LIMITE_BUSCA, relogio=time.monotonic):
    """Busca ao digitar num combobox somente-leitura: as letras digitadas em
    sequência se acumulam ("caf", "cafe m"...) e a seleção pula para o primeiro
    valor que começa com esse texto — ou, se nenhum começar, que o contém em
    qualquer parte. Maiúsculas e acentos são ignorados. Uma pausa maior que
    `tempo_limite` começa uma busca nova; Backspace apaga a última letra.
    Repetir a mesma letra ("c", "c", "c") alterna entre os valores que começam
    com ela.

    Funciona tanto com a lista fechada quanto aberta; se estiver aberta, ela
    continua aberta (só a seleção pula), para o usuário poder continuar
    digitando ou navegar. Retorna a função que trata cada tecla (char, keysym).
    """
    popdown_listbox_path = {"caminho": None}
    estado = {"buffer": "", "ultima_tecla": None, "aviso": None}

    def _sincronizar_listbox_aberta(indice):
        """Atualiza o destaque/scroll da listbox do popdown, se estiver aberta,
        para refletir visualmente o novo valor selecionado."""
        listbox_path = popdown_listbox_path["caminho"]
        if not listbox_path:
            return
        try:
            if not combo.tk.getboolean(combo.tk.eval(f"winfo ismapped {listbox_path}")):
                return
            combo.tk.eval(
                f"{listbox_path} selection clear 0 end; "
                f"{listbox_path} selection set {indice}; "
                f"{listbox_path} activate {indice}; "
                f"{listbox_path} see {indice}"
            )
        except tk.TclError:
            pass

    def _avisar_selecao():
        estado["aviso"] = None
        try:
            combo.event_generate("<<ComboboxSelected>>")
        except tk.TclError:
            pass  # combobox destruído antes do aviso

    def _selecionar(indice):
        if indice == combo.current():
            return
        combo.current(indice)
        _sincronizar_listbox_aberta(indice)
        if estado["aviso"] is not None:
            combo.after_cancel(estado["aviso"])
        estado["aviso"] = combo.after(ATRASO_AVISO_SELECAO_MS, _avisar_selecao)

    def _buscar(texto):
        """Índice do primeiro valor que começa com `texto` ou, senão, que o contém."""
        valores = [normalizar_busca(v) for v in combo.cget("values")]
        for indice, valor in enumerate(valores):
            if valor.startswith(texto):
                return indice
        for indice, valor in enumerate(valores):
            if texto in valor:
                return indice
        return None

    def _proximo_com_inicial(letra):
        """Próximo valor (depois do atual, dando a volta) que começa com `letra`."""
        valores = [normalizar_busca(v) for v in combo.cget("values")]
        atual = combo.current()
        for passo in range(1, len(valores) + 1):
            indice = (atual + passo) % len(valores)
            if valores[indice].startswith(letra):
                return indice
        return None

    def _processar(char, keysym=""):
        agora = relogio()
        if estado["ultima_tecla"] is None or agora - estado["ultima_tecla"] > tempo_limite:
            estado["buffer"] = ""
        estado["ultima_tecla"] = agora

        if keysym == "BackSpace":
            if not estado["buffer"]:
                return "break"
            estado["buffer"] = estado["buffer"][:-1]
            if estado["buffer"]:
                indice = _buscar(estado["buffer"])
                if indice is not None:
                    _selecionar(indice)
            return "break"

        if not char or not char.isprintable() or (char.isspace() and not estado["buffer"]):
            return None  # Enter, setas, Tab etc. seguem o comportamento normal
        estado["buffer"] += normalizar_busca(char)
        buffer = estado["buffer"]

        if len(buffer) > 1 and len(set(buffer)) == 1:
            # Mesma letra repetida: alterna entre os valores que começam com ela,
            # a não ser que exista um valor começando com o texto todo ("ss"...).
            indice = _buscar(buffer)
            if indice is None or not normalizar_busca(combo.cget("values")[indice]).startswith(buffer):
                indice = _proximo_com_inicial(buffer[0])
        else:
            indice = _buscar(buffer)
        if indice is not None:
            _selecionar(indice)
        return "break"

    combo.bind("<KeyPress>", lambda event: _processar(event.char, event.keysym))

    # Enquanto a lista está aberta, o teclado vai para a listbox interna do
    # "popdown" — uma janela Tcl separada, criada por baixo dos panos pelo
    # ttk (fora do controle do Tkinter em Python), então precisa de um bind
    # em Tcl "cru" (via .register + tk.call) apontando direto pro caminho
    # dela, senão digitar uma letra com a lista aberta não tem efeito nenhum.
    try:
        popdown = combo.tk.eval(f"ttk::combobox::PopdownWindow {combo}")
        listbox_path = f"{popdown}.f.l"
        popdown_listbox_path["caminho"] = listbox_path
        funcid = combo.register(_processar)
        combo.tk.call("bind", listbox_path, "<KeyPress>", f'if {{"[{funcid} %A %K]" == "break"}} break')
    except tk.TclError:
        pass

    return _processar
