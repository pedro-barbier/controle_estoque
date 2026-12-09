import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from nucleo import storage, sync
from desktop.ui.ui_utils import ajustar_largura_pelo_conteudo, habilitar_busca_por_letra, manter_foco


class EntradaEstoqueFrame(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.pendentes = {}  # codigo_barras -> item (ver storage.descrever_item_estoque)
        self.em_detalhes = False

        tk.Label(self, text="Registrar para Estoque (Entrada)", font=("TkDefaultFont", 16, "bold")).pack(pady=15)

        # --- Etapa 1: leitura dos produtos ---
        self.scan_step = tk.Frame(self)

        barcode_frame = tk.Frame(self.scan_step)
        barcode_frame.pack(pady=5)
        tk.Label(barcode_frame, text="Código de barras:").pack(side="left")
        self.barcode_var = tk.StringVar()
        self.barcode_entry = tk.Entry(barcode_frame, textvariable=self.barcode_var, width=30)
        self.barcode_entry.pack(side="left", padx=5)
        self.barcode_entry.bind("<Return>", self.on_barcode_submit)
        manter_foco(
            self.barcode_entry,
            condicao=lambda: self.controller.current_frame_name == "EntradaEstoqueFrame" and not self.em_detalhes,
        )

        self.status_label = tk.Label(self.scan_step, text="", fg="red")
        self.status_label.pack()

        columns = ("codigo", "nome", "tipo", "quantidade")
        self.tree = ttk.Treeview(self.scan_step, columns=columns, show="headings", height=10)
        self.tree.heading("codigo", text="Código")
        self.tree.heading("nome", text="Nome")
        self.tree.heading("tipo", text="Tipo")
        self.tree.heading("quantidade", text="Quantidade")
        self.tree.column("codigo", width=140)
        self.tree.column("nome", width=220)
        self.tree.column("tipo", width=150)
        self.tree.column("quantidade", width=90, anchor="center")
        self.tree.pack(pady=10, fill="both", expand=True, padx=20)
        self.tree.bind("<Double-1>", self.on_tree_double_click)

        tk.Label(
            self.scan_step, text="Dica: dê duplo clique em um item para alterar a quantidade manualmente.",
            fg="gray",
        ).pack()

        btn_frame = tk.Frame(self.scan_step)
        btn_frame.pack(pady=10)
        tk.Button(btn_frame, text="Remover Selecionado", command=self.on_remove_selected).pack(side="left", padx=5)
        tk.Button(btn_frame, text="Cancelar Tudo", command=self.on_cancel_all).pack(side="left", padx=5)
        tk.Button(btn_frame, text="Avançar", command=self.on_advance).pack(side="left", padx=5)

        self.scan_step.pack(fill="both", expand=True)

        # --- Etapa 2: origem da entrada ---
        self.details_step = tk.Frame(self)

        form = tk.Frame(self.details_step)
        form.pack(pady=20)
        tk.Label(form, text="Origem:").grid(row=0, column=0, sticky="e", pady=5)
        self.origem_var = tk.StringVar()
        self.origem_combo = ttk.Combobox(
            form, textvariable=self.origem_var, state="readonly", width=33, values=storage.ORIGENS_ENTRADA,
        )
        self.origem_combo.grid(row=0, column=1, pady=5, sticky="w")
        self.origem_combo.bind("<<ComboboxSelected>>", lambda e: self._atualizar_estado_cliente())
        habilitar_busca_por_letra(self.origem_combo)

        tk.Label(form, text="Cliente:").grid(row=1, column=0, sticky="e", pady=5)
        self.cliente_var = tk.StringVar()
        self.cliente_combo = ttk.Combobox(
            form, textvariable=self.cliente_var, state="disabled", width=33, values=[],
        )
        self.cliente_combo.grid(row=1, column=1, pady=5, sticky="w")
        habilitar_busca_por_letra(self.cliente_combo)

        tk.Label(
            self.details_step, text="O cliente só é informado quando a origem for Retorno ou Troca.", fg="gray",
        ).pack()

        btn_frame2 = tk.Frame(self.details_step)
        btn_frame2.pack(pady=15)
        tk.Button(btn_frame2, text="Confirmar Entrada", width=15, command=self.on_confirm_entry).pack(
            side="left", padx=5,
        )
        tk.Button(btn_frame2, text="Voltar", width=15, command=self.on_back_to_scan).pack(side="left", padx=5)

        tk.Button(self, text="Voltar ao Menu", command=self.on_back_to_menu).pack(side="bottom", pady=15)

    def on_show(self):
        self.reset()
        self.show_scan_step()
        self.barcode_entry.focus_set()

    def reset(self):
        self.pendentes = {}
        self.barcode_var.set("")
        self.status_label.config(text="", fg="red")
        self._popular_clientes()
        self.origem_var.set("")
        self._atualizar_estado_cliente()
        self.refresh_tree()

    def _popular_clientes(self):
        clientes = sorted(storage.listar_clientes(), key=lambda c: (c["nome"].lower(), c["unidade"].lower()))
        self.cliente_combo.config(values=[storage.nome_completo_cliente(c) for c in clientes])
        ajustar_largura_pelo_conteudo(self.cliente_combo, minimo=33, maximo=55)

    def _atualizar_estado_cliente(self):
        """Cliente só faz sentido em Retorno/Troca; em Reabastecimento fica desabilitado e vazio."""
        if self.origem_var.get() in storage.ORIGENS_COM_CLIENTE:
            self.cliente_combo.config(state="readonly")
        else:
            self.cliente_var.set("")
            self.cliente_combo.config(state="disabled")

    def show_scan_step(self):
        self.em_detalhes = False
        self.details_step.pack_forget()
        self.scan_step.pack(fill="both", expand=True)

    def show_details_step(self):
        self.em_detalhes = True
        self.scan_step.pack_forget()
        self.details_step.pack(fill="both", expand=True)
        self.origem_combo.focus_set()

    def refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        for codigo, item in self.pendentes.items():
            tipo = f"Caixa ({item['quantidade_pacotes']}un/cada)" if item["e_caixa"] else "Produto"
            self.tree.insert("", "end", iid=codigo, values=(codigo, item["nome"], tipo, item["quantidade"]))

    def on_barcode_submit(self, event=None):
        codigo = self.barcode_var.get().strip()
        self.barcode_var.set("")
        if not codigo:
            return "break"
        item = storage.descrever_item_estoque(codigo)
        if not item:
            self.status_label.config(text=f"Produto com código {codigo} não cadastrado.", fg="red")
            return "break"
        if item["e_caixa"] and (not item["produto_relacionado_codigo"] or item["quantidade_pacotes"] <= 0):
            self.status_label.config(
                text="Caixa sem produto relacionado ou quantidade de pacotes inválida.", fg="red",
            )
            return "break"
        chave = item["codigo_barras"]
        if chave in self.pendentes:
            self.pendentes[chave]["quantidade"] += 1
        else:
            self.pendentes[chave] = {**item, "quantidade": 1}
        rotulo = "Caixa adicionada" if item["e_caixa"] else "Adicionado"
        self.status_label.config(text=f"{rotulo}: {item['nome']}", fg="green")
        self.refresh_tree()
        return "break"

    def on_tree_double_click(self, event):
        codigo = self.tree.identify_row(event.y)
        if not codigo or codigo not in self.pendentes:
            return
        item = self.pendentes[codigo]
        unidade = "caixas" if item["e_caixa"] else "unidades"
        nova_qtd = simpledialog.askinteger(
            "Alterar quantidade",
            f"Nova quantidade de {unidade} para '{item['nome']}':",
            initialvalue=item["quantidade"],
            minvalue=0,
            parent=self,
        )
        if nova_qtd is None:
            return
        if nova_qtd == 0:
            del self.pendentes[codigo]
        else:
            item["quantidade"] = nova_qtd
        self.refresh_tree()
        self.barcode_entry.focus_set()

    def try_advance(self):
        if self.em_detalhes:
            self.on_confirm_entry()
        elif self.pendentes:
            self.on_advance()

    def on_remove_selected(self):
        selecionado = self.tree.selection()
        if not selecionado:
            messagebox.showwarning("Atenção", "Selecione um item da lista para remover.")
            return
        codigo = selecionado[0]
        item = self.pendentes.get(codigo)
        if not item:
            return
        item["quantidade"] -= 1
        if item["quantidade"] <= 0:
            del self.pendentes[codigo]
        self.refresh_tree()
        self.barcode_entry.focus_set()

    def on_cancel_all(self):
        if not self.pendentes or messagebox.askyesno("Cancelar", "Descartar todos os itens lidos?"):
            self.reset()
            self.barcode_entry.focus_set()

    def on_advance(self):
        if not self.pendentes:
            messagebox.showwarning("Atenção", "Nenhum produto lido.")
            return
        self.show_details_step()

    def on_back_to_scan(self):
        self.show_scan_step()
        self.barcode_entry.focus_set()

    def on_confirm_entry(self):
        origem = self.origem_var.get().strip()
        cliente = self.cliente_var.get().strip()
        if origem not in storage.ORIGENS_ENTRADA:
            messagebox.showwarning("Atenção", "Selecione a origem da entrada.")
            return
        if origem in storage.ORIGENS_COM_CLIENTE and not cliente:
            messagebox.showwarning(
                "Atenção", "Selecione o cliente. Cadastre clientes em 'Gerenciar Clientes' no menu principal.",
            )
            return
        itens = storage.expandir_itens_pendentes(self.pendentes)
        storage.registrar_entrada(itens, origem, cliente, self.controller.usuario_logado)
        sync.sincronizar_em_segundo_plano()
        messagebox.showinfo("Sucesso", "Produtos adicionados ao estoque.")
        self.reset()
        self.show_scan_step()
        self.barcode_entry.focus_set()

    def on_back_to_menu(self):
        if self.pendentes and not messagebox.askyesno(
            "Atenção", "Existem itens não finalizados. Deseja voltar e descartá-los?"
        ):
            return
        self.reset()
        self.show_scan_step()
        self.controller.show_frame("MainMenu")
