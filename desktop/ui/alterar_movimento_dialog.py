import tkinter as tk
from datetime import datetime
from tkinter import font as tkfont, messagebox, ttk

from nucleo import storage
from desktop.ui.ui_utils import ajustar_largura_pelo_conteudo, habilitar_busca_por_letra, habilitar_mascara_data

COR_ALTERAR = "#f1c40f"
COR_ALTERAR_ATIVO = "#d4ac0d"


class AlterarMovimentoDialog(tk.Toplevel):
    """Diálogo modal para um administrador alterar uma entrada/saída da
    visualização de estoque: produto (código e nome), quantidade, cliente e,
    numa saída, a data de entrega.

    Após fechar, `resultado` é None se o usuário cancelou ou confirmou sem
    mudar nada (`sem_alteracoes` distingue os dois casos), ou um dict com codigo_barras, nome, quantidade, cliente e data_entrega
    prontos para `storage.alterar_movimento`."""

    def __init__(self, parent, movimento):
        super().__init__(parent)
        self.movimento = movimento
        self.resultado = None
        self.sem_alteracoes = False
        self.e_saida = movimento["tipo"] == "saida"
        self.cliente_habilitado = self.e_saida or movimento["origem_entrada"] in storage.ORIGENS_COM_CLIENTE

        self.title("Alterar Registro")
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.on_cancel)
        self.bind("<Escape>", self.on_cancel)
        self.bind("<Return>", self.on_confirmar)

        title_font = tkfont.Font(size=13, weight="bold")
        tk.Label(self, text="Alterar registro do estoque", font=title_font).pack(padx=20, pady=(20, 10))

        info = tk.Frame(self)
        info.pack(padx=20, fill="x")
        linhas_info = [
            ("Data/Hora:", movimento["data_hora"]),
            ("Tipo:", "Saída" if self.e_saida else "Entrada"),
        ]
        if not self.e_saida:
            linhas_info.append(("Origem:", movimento["origem_entrada"] or "-"))
        linhas_info.append(("Usuário:", movimento["usuario"]))
        for linha, (rotulo, valor) in enumerate(linhas_info):
            tk.Label(info, text=rotulo, fg="gray").grid(row=linha, column=0, sticky="e", padx=5)
            tk.Label(info, text=valor).grid(row=linha, column=1, sticky="w", padx=5)

        form = tk.Frame(self)
        form.pack(padx=20, pady=10)

        tk.Label(form, text="Produto:").grid(row=0, column=0, sticky="e", padx=5, pady=5)
        self.produto_map = self._montar_produtos()
        self.produto_var = tk.StringVar(value=self._rotulo_produto_atual())
        self.produto_combo = ttk.Combobox(
            form, textvariable=self.produto_var, state="readonly", values=list(self.produto_map.keys()),
        )
        self.produto_combo.grid(row=0, column=1, sticky="w", padx=5, pady=5)
        ajustar_largura_pelo_conteudo(self.produto_combo, minimo=35, maximo=60)
        habilitar_busca_por_letra(self.produto_combo)

        tk.Label(form, text="Quantidade:").grid(row=1, column=0, sticky="e", padx=5, pady=5)
        self.quantidade_var = tk.StringVar(value=str(movimento["quantidade"]))
        tk.Spinbox(
            form, textvariable=self.quantidade_var, from_=1, to=999999, width=10,
        ).grid(row=1, column=1, sticky="w", padx=5, pady=5)

        tk.Label(form, text="Cliente:").grid(row=2, column=0, sticky="e", padx=5, pady=5)
        self.cliente_var = tk.StringVar(value=movimento["cliente"] if self.cliente_habilitado else "")
        self.cliente_combo = ttk.Combobox(
            form, textvariable=self.cliente_var, values=self._montar_clientes(),
            state="readonly" if self.cliente_habilitado else "disabled",
        )
        self.cliente_combo.grid(row=2, column=1, sticky="w", padx=5, pady=5)
        ajustar_largura_pelo_conteudo(self.cliente_combo, minimo=35, maximo=60)
        habilitar_busca_por_letra(self.cliente_combo)

        tk.Label(form, text="Data de entrega (DD/MM/AAAA):").grid(row=3, column=0, sticky="e", padx=5, pady=5)
        self.data_var = tk.StringVar(value=movimento["data_entrega"] if self.e_saida else "")
        data_entry = tk.Entry(
            form, textvariable=self.data_var, width=12, state="normal" if self.e_saida else "disabled",
        )
        data_entry.grid(row=3, column=1, sticky="w", padx=5, pady=5)
        habilitar_mascara_data(data_entry)

        avisos = []
        if not self.e_saida:
            avisos.append("Entradas não têm data de entrega.")
            if not self.cliente_habilitado:
                avisos.append("O cliente só é informado em entradas de Retorno ou Troca.")
        avisos.append("O registro fica na mesma posição da lista e o seu nome aparece entre colchetes no usuário.")
        tk.Label(self, text="\n".join(avisos), fg="gray", justify="left").pack(padx=20)

        botoes = tk.Frame(self)
        botoes.pack(pady=(10, 20))
        tk.Button(
            botoes, text="Salvar Alterações", width=16, command=self.on_confirmar,
            fg="black", bg=COR_ALTERAR, activeforeground="black", activebackground=COR_ALTERAR_ATIVO,
        ).pack(side="left", padx=5)
        tk.Button(botoes, text="Cancelar", width=10, command=self.on_cancel).pack(side="left", padx=5)

        self.update_idletasks()
        largura, altura = self.winfo_reqwidth(), self.winfo_reqheight()
        x = parent.winfo_rootx() + (parent.winfo_width() - largura) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - altura) // 2
        self.geometry(f"{largura}x{altura}+{max(x, 0)}+{max(y, 0)}")

        self.transient(parent)
        self.grab_set()
        self.produto_combo.focus_set()

    def _montar_produtos(self):
        """Rótulo "Nome (código)" -> (código, nome) dos produtos cadastrados,
        sem caixas (os registros sempre guardam o produto final). Se o produto
        atual do registro não estiver mais cadastrado, entra na lista mesmo
        assim, para o registro poder ser salvo sem trocar de produto."""
        produtos = [p for p in storage.listar_produtos() if p["e_caixa"] != "sim"]
        produtos.sort(key=lambda p: p["nome"].lower())
        mapa = {f"{p['nome']} ({p['codigo_barras']})": (p["codigo_barras"], p["nome"]) for p in produtos}
        if not any(codigo == self.movimento["codigo_barras"] for codigo, _ in mapa.values()):
            atual = (self.movimento["codigo_barras"], self.movimento["nome"])
            mapa = {f"{atual[1]} ({atual[0]})": atual, **mapa}
        return mapa

    def _rotulo_produto_atual(self):
        for rotulo, (codigo, _) in self.produto_map.items():
            if codigo == self.movimento["codigo_barras"]:
                return rotulo
        return ""

    def _montar_clientes(self):
        clientes = sorted(storage.listar_clientes(), key=lambda c: (c["nome"].lower(), c["unidade"].lower()))
        nomes = [storage.nome_completo_cliente(c) for c in clientes]
        atual = self.movimento["cliente"]
        if atual and atual not in nomes:
            nomes.insert(0, atual)
        return nomes

    def on_confirmar(self, event=None):
        produto = self.produto_map.get(self.produto_var.get())
        if not produto:
            messagebox.showwarning("Atenção", "Selecione o produto.", parent=self)
            return

        try:
            quantidade = int(self.quantidade_var.get().strip())
        except ValueError:
            quantidade = 0
        if quantidade <= 0:
            messagebox.showwarning("Atenção", "Informe uma quantidade inteira maior que zero.", parent=self)
            return

        cliente = self.cliente_var.get().strip() if self.cliente_habilitado else ""
        if self.cliente_habilitado and not cliente:
            messagebox.showwarning("Atenção", "Selecione o cliente.", parent=self)
            return

        data_entrega = self.data_var.get().strip() if self.e_saida else ""
        if self.e_saida:
            try:
                datetime.strptime(data_entrega, "%d/%m/%Y")
            except ValueError:
                messagebox.showwarning(
                    "Atenção", "Informe uma data de entrega válida no formato DD/MM/AAAA.", parent=self,
                )
                return

        codigo, nome = produto
        novo = {
            "codigo_barras": codigo,
            "nome": nome,
            "quantidade": quantidade,
            "cliente": cliente,
            "data_entrega": data_entrega,
        }
        original = {
            "codigo_barras": self.movimento["codigo_barras"],
            "nome": self.movimento["nome"],
            "quantidade": int(self.movimento["quantidade"]),
            "cliente": self.movimento["cliente"] if self.cliente_habilitado else "",
            "data_entrega": self.movimento["data_entrega"] if self.e_saida else "",
        }
        if novo == original:
            self.sem_alteracoes = True
        else:
            self.resultado = novo
        self.destroy()

    def on_cancel(self, event=None):
        self.resultado = None
        self.destroy()
