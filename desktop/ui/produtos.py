import tkinter as tk
from tkinter import messagebox, ttk

from nucleo import storage, sync
from desktop.ui.alterar_movimento_dialog import COR_ALTERAR, COR_ALTERAR_ATIVO
from desktop.ui.ui_utils import habilitar_busca_por_letra


ROTULOS_POR_UNIDADE = {
    "kg": "Peso:",
    "g": "Peso:",
    "ml": "Volume:",
    "unidades": "Quantidade:",
}

MODO_CADASTRO = "cadastro"
MODO_ALTERACAO = "alteracao"


def _formatar_numero(valor):
    """'250.0' -> '250', '0.5' -> '0.5' (como o usuário digitaria)."""
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return str(valor or "")
    return str(int(numero)) if numero == int(numero) else f"{numero:g}"


class ProdutosFrame(tk.Frame):
    """Cadastro, alteração e remoção de produtos numa tela só.

    O usuário lê (ou digita) o código de barras: se já existe um produto com
    esse código, o formulário aparece com os dados dele para alterar ou
    remover; senão, aparece em branco para cadastrar. Enquanto o formulário
    está aberto o campo do código fica travado (Cancelar libera), para uma
    leitura nova não trocar o produto no meio da edição.
    """

    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.codigo_atual = None
        self.modo = None
        self.relacionado_map = {}
        self._carregando = False

        tk.Label(self, text="Produtos", font=("TkDefaultFont", 16, "bold")).pack(pady=15)

        barcode_frame = tk.Frame(self)
        barcode_frame.pack(pady=10)
        tk.Label(barcode_frame, text="Código de barras:").pack(side="left")
        self.barcode_var = tk.StringVar()
        self.barcode_entry = tk.Entry(barcode_frame, textvariable=self.barcode_var, width=30)
        self.barcode_entry.pack(side="left", padx=5)
        self.barcode_entry.bind("<Return>", self.on_barcode_submit)
        self.buscar_button = tk.Button(barcode_frame, text="Buscar", command=self.on_barcode_submit)
        self.buscar_button.pack(side="left")

        tk.Label(
            self, text="Leia ou digite o código: se o produto já existir, os dados dele aparecem para alterar "
                       "ou remover; se não, preencha os campos para cadastrar.",
            fg="gray", wraplength=520, justify="center",
        ).pack()

        self.status_label = tk.Label(self, text="", fg="red")
        self.status_label.pack(pady=(5, 0))

        self.form_frame = tk.Frame(self)

        tk.Label(self.form_frame, text="Nome do produto:").grid(row=0, column=0, sticky="e", pady=5)
        self.nome_var = tk.StringVar()
        self.nome_entry = tk.Entry(self.form_frame, textvariable=self.nome_var, width=35)
        self.nome_entry.grid(row=0, column=1, pady=5)

        self.valor_label = tk.Label(self.form_frame, text="Peso:")
        self.valor_label.grid(row=1, column=0, sticky="e", pady=5)
        valor_sub = tk.Frame(self.form_frame)
        valor_sub.grid(row=1, column=1, sticky="w")
        self.valor_var = tk.StringVar()
        tk.Entry(valor_sub, textvariable=self.valor_var, width=15).pack(side="left")
        self.unidade_var = tk.StringVar(value="g")
        ttk.Combobox(
            valor_sub, textvariable=self.unidade_var, state="readonly", width=8,
            values=["kg", "g", "ml", "unidades"],
        ).pack(side="left", padx=5)
        self.unidade_var.trace_add("write", self._atualizar_rotulo_valor)

        tk.Label(self.form_frame, text="É caixa?").grid(row=2, column=0, sticky="e", pady=5)
        self.caixa_var = tk.StringVar(value="nao")
        caixa_sub = tk.Frame(self.form_frame)
        caixa_sub.grid(row=2, column=1, sticky="w")
        tk.Radiobutton(caixa_sub, text="Sim", variable=self.caixa_var, value="sim",
                       command=self.on_caixa_change).pack(side="left")
        tk.Radiobutton(caixa_sub, text="Não", variable=self.caixa_var, value="nao",
                       command=self.on_caixa_change).pack(side="left")

        tk.Label(self.form_frame, text="Quantidade de pacotes:").grid(row=3, column=0, sticky="e", pady=5)
        self.qtd_var = tk.StringVar()
        self.qtd_entry = tk.Entry(self.form_frame, textvariable=self.qtd_var, width=35, state="disabled")
        self.qtd_entry.grid(row=3, column=1, pady=5)

        tk.Label(self.form_frame, text="Produto relacionado:").grid(row=4, column=0, sticky="e", pady=5)
        self.relacionado_var = tk.StringVar()
        self.relacionado_combo = ttk.Combobox(
            self.form_frame, textvariable=self.relacionado_var, state="disabled", width=33, values=[],
        )
        self.relacionado_combo.grid(row=4, column=1, pady=5)
        self.relacionado_combo.bind("<<ComboboxSelected>>", self._autopreencher_caixa)
        habilitar_busca_por_letra(self.relacionado_combo)
        self.qtd_var.trace_add("write", self._autopreencher_caixa)

        btn_frame = tk.Frame(self.form_frame)
        btn_frame.grid(row=5, column=0, columnspan=2, pady=15)
        self.salvar_button = tk.Button(btn_frame, text="Cadastrar Produto", width=18, command=self.on_save)
        self.salvar_button.pack(side="left", padx=5)
        self.remover_button = tk.Button(
            btn_frame, text="Remover Produto", width=16, command=self.on_remover,
            fg="white", bg="#b03a2e", activeforeground="white", activebackground="#922b21",
        )
        tk.Button(btn_frame, text="Cancelar", width=12, command=self.on_cancel).pack(side="right", padx=5)
        self._cores_salvar = {
            MODO_CADASTRO: {"bg": "#1e8449", "fg": "white", "activebackground": "#186a3b",
                            "activeforeground": "white"},
            MODO_ALTERACAO: {"bg": COR_ALTERAR, "fg": "black", "activebackground": COR_ALTERAR_ATIVO,
                             "activeforeground": "black"},
        }

        tk.Button(self, text="Voltar ao Menu", command=self.on_back_to_menu).pack(side="bottom", pady=15)

    # --- estado da tela --------------------------------------------------

    def on_show(self):
        self.reset()

    def reset(self):
        """Volta ao início: formulário escondido e campo do código liberado e vazio."""
        self._carregando = True
        try:
            self.codigo_atual = None
            self.modo = None
            self.barcode_var.set("")
            self.barcode_entry.config(state="normal")
            self.buscar_button.config(state="normal")
            self._preencher_formulario(None)
            self.status_label.config(text="", fg="red")
            self.form_frame.pack_forget()
        finally:
            self._carregando = False
        self.barcode_entry.focus_set()

    def _preencher_formulario(self, produto):
        """Preenche os campos com o produto (ou limpa, com None), sem disparar o
        preenchimento automático de caixa."""
        self.nome_var.set(produto["nome"] if produto else "")
        self.valor_var.set(_formatar_numero(produto["valor"]) if produto else "")
        self.unidade_var.set((produto["unidade_medida"] if produto else "") or "g")
        self._atualizar_rotulo_valor()
        e_caixa = bool(produto) and produto["e_caixa"] == "sim"
        self.caixa_var.set("sim" if e_caixa else "nao")
        self.qtd_var.set(produto["quantidade_pacotes"] if e_caixa else "")
        self._aplicar_estado_caixa()
        self.relacionado_var.set("")
        if e_caixa:
            exibicao = next(
                (texto for texto, codigo in self.relacionado_map.items() if codigo == produto["produto_relacionado"]),
                "",
            )
            self.relacionado_var.set(exibicao)

    def _mostrar_formulario(self, modo):
        self.modo = modo
        self.barcode_entry.config(state="disabled")
        self.buscar_button.config(state="disabled")
        self.salvar_button.config(
            text="Cadastrar Produto" if modo == MODO_CADASTRO else "Salvar Alterações", **self._cores_salvar[modo],
        )
        if modo == MODO_ALTERACAO:
            self.remover_button.pack(side="left", padx=5)
        else:
            self.remover_button.pack_forget()
        self.form_frame.pack(pady=10)
        self.nome_entry.focus_set()
        self.nome_entry.icursor("end")

    def _atualizar_rotulo_valor(self, *_args):
        self.valor_label.config(text=ROTULOS_POR_UNIDADE.get(self.unidade_var.get(), "Peso:"))

    def on_caixa_change(self):
        if self.caixa_var.get() != "sim":
            self.qtd_var.set("")
            self.relacionado_var.set("")
        self._aplicar_estado_caixa()

    def _aplicar_estado_caixa(self):
        if self.caixa_var.get() == "sim":
            self.qtd_entry.config(state="normal")
            self._popular_produtos_relacionados()
            self.relacionado_combo.config(state="readonly")
        else:
            self.qtd_entry.config(state="disabled")
            self.relacionado_map = {}
            self.relacionado_combo.config(values=[], state="disabled")

    def _popular_produtos_relacionados(self):
        # Só produtos que não são caixas, e nunca o próprio produto em edição.
        produtos = [
            p for p in storage.listar_produtos()
            if p["e_caixa"] != "sim" and p["codigo_barras"] != self.codigo_atual
        ]
        produtos.sort(key=lambda p: p["nome"].lower())
        self.relacionado_map = {f"{p['nome']} ({p['codigo_barras']})": p["codigo_barras"] for p in produtos}
        self.relacionado_combo.config(values=list(self.relacionado_map.keys()))

    def _autopreencher_caixa(self, *_args):
        """No cadastro de uma caixa, sugere nome e peso/volume a partir do produto
        relacionado e da quantidade de pacotes. Na alteração não mexe no que o
        usuário já tinha cadastrado."""
        if self._carregando or self.modo != MODO_CADASTRO or self.caixa_var.get() != "sim":
            return
        codigo_relacionado = self.relacionado_map.get(self.relacionado_var.get().strip())
        if not codigo_relacionado:
            return
        relacionado = storage.buscar_produto(codigo_relacionado)
        if not relacionado:
            return
        self.nome_var.set(f"Caixa {relacionado['nome']}")
        qtd = self.qtd_var.get().strip()
        if not qtd.isdigit() or int(qtd) <= 0:
            return
        try:
            valor_relacionado = float(relacionado["valor"])
        except (TypeError, ValueError):
            return
        self.valor_var.set(_formatar_numero(valor_relacionado * int(qtd)))
        self.unidade_var.set(relacionado["unidade_medida"] or "g")

    # --- ações -----------------------------------------------------------

    def on_barcode_submit(self, event=None):
        if self.modo:
            return "break"
        codigo = self.barcode_var.get().strip()
        if not codigo:
            return "break"
        self.codigo_atual = codigo
        existente = storage.buscar_produto(codigo)
        self._carregando = True
        try:
            if existente:
                self._mostrar_formulario(MODO_ALTERACAO)
                self._preencher_formulario(existente)
                self.status_label.config(
                    text=f"Produto cadastrado: {existente['nome']}. Altere os dados e salve, ou remova o produto.",
                    fg="#1a5276",
                )
            else:
                self._mostrar_formulario(MODO_CADASTRO)
                self._preencher_formulario(None)
                self.status_label.config(
                    text=f"Código {codigo} não cadastrado. Preencha os dados para cadastrar o produto.",
                    fg="green",
                )
        finally:
            self._carregando = False
        return "break"

    def _ler_formulario(self):
        """Valida os campos e devolve os dados do produto, ou None (já avisando o usuário)."""
        nome = self.nome_var.get().strip()
        valor = self.valor_var.get().strip()
        unidade = self.unidade_var.get()
        e_caixa = self.caixa_var.get() == "sim"
        qtd = self.qtd_var.get().strip()

        if not nome:
            messagebox.showwarning("Atenção", "Informe o nome do produto.")
            return None
        try:
            valor_val = float(valor.replace(",", "."))
        except ValueError:
            rotulo = ROTULOS_POR_UNIDADE.get(unidade, "Valor").rstrip(":")
            messagebox.showwarning("Atenção", f"{rotulo} inválido. Use apenas números.")
            return None
        if e_caixa and (not qtd.isdigit() or int(qtd) <= 0):
            messagebox.showwarning("Atenção", "Informe a quantidade de pacotes (número inteiro maior que zero).")
            return None
        produto_relacionado = ""
        if e_caixa:
            produto_relacionado = self.relacionado_map.get(self.relacionado_var.get().strip())
            if not produto_relacionado:
                messagebox.showwarning(
                    "Atenção",
                    "Selecione o produto relacionado à caixa (o produto que deve receber a "
                    "quantidade quando a caixa for lida no estoque).",
                )
                return None
        return {
            "nome": nome, "valor": valor_val, "unidade_medida": unidade, "e_caixa": e_caixa,
            "quantidade_pacotes": qtd if e_caixa else "", "produto_relacionado": produto_relacionado,
        }

    def on_save(self):
        if not self.codigo_atual or not self.modo:
            messagebox.showwarning("Atenção", "Leia um código de barras antes de salvar.")
            return
        dados = self._ler_formulario()
        if dados is None:
            return
        argumentos = (
            self.codigo_atual, dados["nome"], dados["valor"], dados["unidade_medida"], dados["e_caixa"],
            dados["quantidade_pacotes"], dados["produto_relacionado"],
        )
        if self.modo == MODO_CADASTRO:
            if storage.buscar_produto(self.codigo_atual):
                messagebox.showerror(
                    "Cadastro", "Esse código acabou de ser cadastrado (talvez em outra máquina). Busque-o de novo.",
                )
                self.reset()
                return
            storage.adicionar_produto(*argumentos)
            mensagem = f"Produto '{dados['nome']}' cadastrado com sucesso."
        else:
            atual = storage.buscar_produto(self.codigo_atual)
            if atual and atual["nome"] != dados["nome"]:
                registros = storage.contar_registros_do_produto(self.codigo_atual, atual["nome"])
                if registros and not messagebox.askyesno(
                    "Confirmar alteração",
                    f"Renomear o produto '{atual['nome']}' para '{dados['nome']}'?\n\n"
                    f"{registros} registro(s) de estoque lançados com ele também passarão a ter o "
                    "nome novo, em todas as máquinas.",
                ):
                    return
            try:
                alterado = storage.alterar_produto(*argumentos)
            except ValueError as exc:
                messagebox.showerror("Alteração não permitida", str(exc))
                return
            if not alterado:
                messagebox.showerror(
                    "Alteração", "Esse produto não existe mais (pode ter sido removido em outra máquina).",
                )
                self.reset()
                return
            mensagem = f"Produto '{dados['nome']}' alterado com sucesso."
        sync.sincronizar_em_segundo_plano()
        messagebox.showinfo("Sucesso", mensagem)
        self.reset()

    def on_remover(self):
        if self.modo != MODO_ALTERACAO or not self.codigo_atual:
            return
        produto = storage.buscar_produto(self.codigo_atual)
        if not produto:
            messagebox.showerror("Remover", "Esse produto não existe mais (pode ter sido removido em outra máquina).")
            self.reset()
            return
        if not messagebox.askyesno(
            "Confirmar remoção",
            f"Remover o produto '{produto['nome']}' ({self.codigo_atual}) do cadastro?\n\n"
            "Os registros de estoque já lançados com ele continuam no histórico.",
        ):
            return
        try:
            storage.remover_produto(self.codigo_atual)
        except ValueError as exc:
            messagebox.showerror("Remoção não permitida", str(exc))
            return
        sync.sincronizar_em_segundo_plano()
        messagebox.showinfo("Sucesso", f"Produto '{produto['nome']}' removido do cadastro.")
        self.reset()

    def on_cancel(self):
        self.reset()

    def try_advance(self):
        if self.modo:
            self.on_save()

    def on_back_to_menu(self):
        if self.modo and not messagebox.askyesno(
            "Atenção", "Existe um cadastro ou alteração em andamento. Deseja descartar e voltar ao menu?"
        ):
            return
        self.reset()
        self.controller.show_frame("MainMenu")
