import tkinter as tk
from tkinter import messagebox, ttk

from nucleo import storage, sync
from desktop.ui.alterar_movimento_dialog import COR_ALTERAR, COR_ALTERAR_ATIVO


class ClientesFrame(tk.Frame):
    """Cadastro de clientes. Selecionar um cliente na lista preenche o formulário
    com os dados dele, para alterar (botão Alterar); Limpar volta a cadastrar."""

    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.cliente_em_edicao = None  # uuid do cliente selecionado, ou None

        tk.Label(self, text="Gerenciar Clientes", font=("TkDefaultFont", 16, "bold")).pack(pady=15)

        form = tk.Frame(self)
        form.pack(pady=10)

        tk.Label(form, text="Nome do cliente:").grid(row=0, column=0, sticky="e", padx=5, pady=5)
        self.nome_var = tk.StringVar()
        self.nome_entry = tk.Entry(form, textvariable=self.nome_var, width=32)
        self.nome_entry.grid(row=0, column=1, pady=5)
        self.nome_entry.bind("<Return>", self.on_enter)

        tk.Label(form, text="Unidade/Localidade (opcional):").grid(row=1, column=0, sticky="e", padx=5, pady=5)
        self.unidade_var = tk.StringVar()
        self.unidade_entry = tk.Entry(form, textvariable=self.unidade_var, width=32)
        self.unidade_entry.grid(row=1, column=1, pady=5)
        self.unidade_entry.bind("<Return>", self.on_enter)

        tk.Label(
            form, text="Use a unidade para clientes com mais de um estabelecimento\n"
            "(ex.: mesmo cliente, filiais diferentes).",
            fg="gray", justify="left",
        ).grid(row=2, column=0, columnspan=2, sticky="w", padx=5)

        botoes = tk.Frame(form)
        botoes.grid(row=3, column=0, columnspan=2, pady=12)
        tk.Button(botoes, text="Adicionar Cliente", command=self.on_add).pack(side="left", padx=5)
        self.alterar_button = tk.Button(
            botoes, text="Alterar", command=self.on_alterar, state="disabled",
            fg="black", bg=COR_ALTERAR, activeforeground="black", activebackground=COR_ALTERAR_ATIVO,
            disabledforeground="#8a7a40",
        )
        self.alterar_button.pack(side="left", padx=5)
        tk.Button(botoes, text="Limpar", command=self.limpar_formulario).pack(side="left", padx=5)

        self.status_label = tk.Label(self, text="", fg="red")
        self.status_label.pack()

        columns = ("nome", "unidade")
        self.tree = ttk.Treeview(self, columns=columns, show="headings", height=12)
        self.tree.heading("nome", text="Cliente")
        self.tree.heading("unidade", text="Unidade/Localidade")
        self.tree.column("nome", width=300)
        self.tree.column("unidade", width=240)
        self.tree.pack(pady=10, fill="both", expand=True, padx=20)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        tk.Button(self, text="Remover Selecionado", command=self.on_remove).pack(pady=5)

        tk.Button(self, text="Voltar ao Menu", command=self.on_back_to_menu).pack(side="bottom", pady=15)

    def on_show(self):
        self.limpar_formulario()
        self.refresh_tree()

    def limpar_formulario(self):
        """Volta ao modo de cadastro: campos vazios, nenhum cliente selecionado."""
        self.cliente_em_edicao = None
        self.alterar_button.config(state="disabled")
        self.nome_var.set("")
        self.unidade_var.set("")
        self.status_label.config(text="", fg="red")
        if self.tree.selection():
            self.tree.selection_remove(self.tree.selection())
        self.nome_entry.focus_set()

    def on_select(self, event=None):
        selecionado = self.tree.selection()
        if len(selecionado) != 1:
            return
        cliente = next((c for c in storage.listar_clientes() if c["id"] == selecionado[0]), None)
        if not cliente:
            return
        self.cliente_em_edicao = cliente["id"]
        self.nome_var.set(cliente["nome"])
        self.unidade_var.set(cliente["unidade"])
        self.alterar_button.config(state="normal")
        self.status_label.config(
            text=f"Alterando '{storage.nome_completo_cliente(cliente)}': edite os campos e clique em Alterar.",
            fg="#1a5276",
        )

    def on_enter(self, event=None):
        """Enter nos campos: altera o cliente selecionado, ou cadastra um novo."""
        if self.cliente_em_edicao:
            self.on_alterar()
        else:
            self.on_add()
        return "break"

    def on_alterar(self):
        if not self.cliente_em_edicao:
            messagebox.showwarning("Atenção", "Selecione na lista o cliente que deseja alterar.")
            return
        cliente = next((c for c in storage.listar_clientes() if c["id"] == self.cliente_em_edicao), None)
        if not cliente:
            messagebox.showerror("Alterar", "Esse cliente não existe mais (pode ter sido removido em outra máquina).")
            self.limpar_formulario()
            self.refresh_tree()
            return
        nome = self.nome_var.get().strip()
        unidade = self.unidade_var.get().strip()
        if not nome:
            self.status_label.config(text="Informe o nome do cliente.", fg="red")
            return
        antes = storage.nome_completo_cliente(cliente)
        depois = storage.nome_completo_cliente({"nome": nome, "unidade": unidade})
        if (nome, unidade) == (cliente["nome"], cliente["unidade"]):
            self.status_label.config(text="Nenhuma alteração feita nos dados do cliente.", fg="red")
            return
        registros = storage.contar_registros_do_cliente(antes)
        aviso_registros = (
            f"\n\n{registros} registro(s) de estoque lançados com esse cliente também "
            "passarão a ter o nome novo, em todas as máquinas."
            if registros and antes != depois else ""
        )
        if not messagebox.askyesno(
            "Confirmar alteração", f"Alterar o cliente '{antes}' para '{depois}'?{aviso_registros}",
        ):
            return
        try:
            alterado = storage.alterar_cliente(self.cliente_em_edicao, nome, unidade)
        except ValueError as exc:
            self.status_label.config(text=str(exc), fg="red")
            return
        if not alterado:
            messagebox.showerror("Alterar", "Esse cliente não existe mais (pode ter sido removido em outra máquina).")
        else:
            sync.sincronizar_em_segundo_plano()
        self.limpar_formulario()
        self.refresh_tree()
        if alterado:
            self.status_label.config(text=f"Cliente alterado para '{depois}'.", fg="green")

    def refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        clientes = sorted(storage.listar_clientes(), key=lambda c: (c["nome"].lower(), c["unidade"].lower()))
        for cliente in clientes:
            self.tree.insert("", "end", iid=cliente["id"], values=(cliente["nome"], cliente["unidade"]))

    def on_add(self, event=None):
        nome = self.nome_var.get().strip()
        unidade = self.unidade_var.get().strip()
        if not nome:
            self.status_label.config(text="Informe o nome do cliente.", fg="red")
            return "break"
        clientes = storage.listar_clientes()
        ja_existe = any(
            c["nome"].strip().lower() == nome.lower() and c["unidade"].strip().lower() == unidade.lower()
            for c in clientes
        )
        if ja_existe:
            self.status_label.config(text="Esse cliente (com essa unidade) já está cadastrado.", fg="red")
            return "break"
        storage.adicionar_cliente(nome, unidade)
        sync.sincronizar_em_segundo_plano()
        self.limpar_formulario()
        self.refresh_tree()
        self.status_label.config(text=f"Cliente '{nome}' adicionado.", fg="green")
        return "break"

    def try_advance(self):
        self.on_enter()

    def on_remove(self):
        selecionado = self.tree.selection()
        if not selecionado:
            messagebox.showwarning("Atenção", "Selecione um cliente da lista para remover.")
            return
        cliente_id = selecionado[0]
        cliente = next((c for c in storage.listar_clientes() if c["id"] == cliente_id), None)
        if not cliente:
            return
        nome_completo = storage.nome_completo_cliente(cliente)
        if messagebox.askyesno("Confirmar", f"Remover o cliente '{nome_completo}' do cadastro?"):
            storage.remover_cliente(cliente_id)
            sync.sincronizar_em_segundo_plano()
            self.limpar_formulario()
            self.refresh_tree()
            self.status_label.config(text=f"Cliente '{nome_completo}' removido.", fg="green")

    def on_back_to_menu(self):
        self.controller.show_frame("MainMenu")
