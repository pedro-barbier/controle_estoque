import threading
from datetime import datetime

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from openpyxl import Workbook

from nucleo import storage, sync, sync_config
from desktop.ui.alterar_movimento_dialog import COR_ALTERAR, COR_ALTERAR_ATIVO, AlterarMovimentoDialog
from desktop.ui.confirmar_exclusao_dialog import ConfirmarExclusaoDialog
from desktop.ui.ui_utils import ajustar_largura_pelo_conteudo, habilitar_busca_por_letra, habilitar_mascara_data

COLUNAS_MOVIMENTOS = ("data_hora", "tipo", "origem", "codigo", "nome", "quantidade", "cliente", "data_entrega", "usuario")
HEADERS_MOVIMENTOS = {
    "data_hora": "Data/Hora",
    "tipo": "Tipo",
    "origem": "Origem",
    "codigo": "Código",
    "nome": "Nome",
    "quantidade": "Qtd.",
    "cliente": "Cliente",
    "data_entrega": "Entrega",
    "usuario": "Usuário",
}
WIDTHS_MOVIMENTOS = {
    "data_hora": 130, "tipo": 70, "origem": 110, "codigo": 110, "nome": 200,
    "quantidade": 55, "cliente": 130, "data_entrega": 90, "usuario": 100,
}

COLUNAS_REAIS = ("codigo", "nome", "quantidade")
HEADERS_REAIS = {
    "codigo": "Código",
    "nome": "Nome",
    "quantidade": "Quantidade em Estoque",
}
WIDTHS_REAIS = {"codigo": 150, "nome": 320, "quantidade": 180}

# A que data o intervalo Data Inicial/Data Final se refere.
DATA_REGISTRO = "Data de registro"
DATA_ENTREGA = "Data de entrega"


class VisualizarEstoqueFrame(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller

        tk.Label(self, text="Visualizar Estoque", font=("TkDefaultFont", 16, "bold")).pack(pady=15)

        # Duas linhas independentes (cada uma com seu próprio pack), para a
        # largura de uma não abrir espaços na outra.
        filtro_frame = tk.Frame(self)
        filtro_frame.pack(pady=5)
        linha1 = tk.Frame(filtro_frame)
        linha1.pack(pady=3)
        linha2 = tk.Frame(filtro_frame)
        linha2.pack(pady=(8, 0))

        tk.Label(linha1, text="Tipo:").pack(side="left", padx=5)
        self.tipo_var = tk.StringVar(value="todos")
        self.tipo_combo = ttk.Combobox(
            linha1, textvariable=self.tipo_var, state="readonly", width=10,
            values=["todos", "entrada", "saida"],
        )
        self.tipo_combo.pack(side="left", padx=5)

        tk.Label(linha1, text="Cliente:").pack(side="left", padx=(15, 5))
        self.cliente_var = tk.StringVar(value="todos")
        self.cliente_combo = ttk.Combobox(
            linha1, textvariable=self.cliente_var, state="readonly", width=18, values=["todos"],
        )
        self.cliente_combo.pack(side="left", padx=5)
        self.cliente_combo.bind("<<ComboboxSelected>>", lambda e: self.aplicar_filtros())
        habilitar_busca_por_letra(self.cliente_combo)

        tk.Label(linha1, text="Produto:").pack(side="left", padx=(15, 5))
        self.produto_var = tk.StringVar(value="todos")
        self.produto_map = {}
        self.produto_combo = ttk.Combobox(
            linha1, textvariable=self.produto_var, state="readonly", width=25, values=["todos"],
        )
        self.produto_combo.pack(side="left", padx=5)
        self.produto_combo.bind("<<ComboboxSelected>>", lambda e: self.aplicar_filtros())
        habilitar_busca_por_letra(self.produto_combo)

        self.quantidades_reais_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            linha2, text="Quantidades reais", variable=self.quantidades_reais_var,
            command=self.on_toggle_quantidades_reais,
        ).pack(side="left", padx=5)

        tk.Label(linha2, text="Filtrar por:").pack(side="left", padx=(25, 5))
        self.campo_data_var = tk.StringVar(value=DATA_REGISTRO)
        self.campo_data_combo = ttk.Combobox(
            linha2, textvariable=self.campo_data_var, state="readonly", width=16,
            values=[DATA_REGISTRO, DATA_ENTREGA],
        )
        self.campo_data_combo.pack(side="left", padx=5)
        self.campo_data_combo.bind("<<ComboboxSelected>>", lambda e: self._ao_trocar_campo_data())

        # As barras de DD/MM/AAAA entram sozinhas (ver habilitar_mascara_data).
        tk.Label(linha2, text="Data Inicial:").pack(side="left", padx=(15, 5))
        self.data_inicio_var = tk.StringVar()
        self.data_inicio_entry = tk.Entry(linha2, textvariable=self.data_inicio_var, width=12)
        self.data_inicio_entry.pack(side="left", padx=5)
        habilitar_mascara_data(self.data_inicio_entry)

        tk.Label(linha2, text="Data Final:").pack(side="left", padx=(15, 5))
        self.data_fim_var = tk.StringVar()
        self.data_fim_entry = tk.Entry(linha2, textvariable=self.data_fim_var, width=12)
        self.data_fim_entry.pack(side="left", padx=5)
        habilitar_mascara_data(self.data_fim_entry)

        btn_filtro_frame = tk.Frame(self)
        btn_filtro_frame.pack(pady=5)
        tk.Button(btn_filtro_frame, text="Filtrar", command=self.aplicar_filtros).pack(side="left", padx=5)
        tk.Button(btn_filtro_frame, text="Limpar Filtros", command=self.limpar_filtros).pack(side="left", padx=5)
        tk.Button(
            btn_filtro_frame, text="Exportar para Excel", command=self.exportar_excel,
            fg="white", bg="#1e8449", activeforeground="white", activebackground="#186a3b",
        ).pack(side="left", padx=5)
        tk.Button(
            btn_filtro_frame, text="Alterar", command=self.on_alterar_selecionado,
            fg="black", bg=COR_ALTERAR, activeforeground="black", activebackground=COR_ALTERAR_ATIVO,
        ).pack(side="left", padx=5)
        tk.Button(
            btn_filtro_frame, text="Excluir Selecionados", command=self.on_excluir_selecionados,
            fg="white", bg="#b03a2e", activeforeground="white", activebackground="#922b21",
        ).pack(side="left", padx=5)

        # Numa secundária, mostra se a lista já tem os registros mais recentes
        # da principal (ver _buscar_atualizacoes).
        self.atualizacao_label = tk.Label(self, text="", fg="gray")
        self.atualizacao_label.pack()

        # selectmode="extended": Ctrl+clique (e Shift+clique) seleciona vários registros.
        self.tree = ttk.Treeview(
            self, columns=COLUNAS_MOVIMENTOS, show="headings", height=14, selectmode="extended",
        )
        self.movimentos_por_item = {}
        self._configurar_colunas(COLUNAS_MOVIMENTOS, HEADERS_MOVIMENTOS, WIDTHS_MOVIMENTOS)
        self.tree.pack(pady=10, fill="both", expand=True, padx=20)

        tk.Button(self, text="Voltar ao Menu", command=self.on_back_to_menu).pack(side="bottom", pady=15)

    def on_show(self):
        self.limpar_filtros()
        self._buscar_atualizacoes()

    def _buscar_atualizacoes(self):
        """Numa secundária, sincroniza ao abrir a tela (sem travar a janela) e
        recarrega a lista, mantendo os filtros, com o que veio da principal."""
        config = sync_config.carregar()
        if config["papel"] != sync_config.PAPEL_SECUNDARIA:
            self.atualizacao_label.config(text="")
            return
        self.atualizacao_label.config(text="Buscando registros mais recentes da máquina principal...", fg="gray")
        resultado = {}

        def rodar():
            try:
                sync.sincronizar_e_registrar(config["principal_ip"], config["principal_porta"])
            except sync.ErroSincronizacao as exc:
                resultado["erro"] = str(exc)
            resultado["fim"] = True

        def verificar():
            if not resultado.get("fim"):
                self.after(200, verificar)
                return
            if self.controller.current_frame_name != "VisualizarEstoqueFrame":
                return
            if "erro" in resultado:
                self.atualizacao_label.config(
                    text=f"Mostrando os dados desta máquina — sem contato com a principal: {resultado['erro']}",
                    fg="#b03a2e",
                )
                return
            self._popular_produtos()
            self._popular_clientes()
            self.aplicar_filtros()
            self.atualizacao_label.config(
                text=f"Atualizado com a máquina principal às {datetime.now():%H:%M}.", fg="gray",
            )

        threading.Thread(target=rodar, daemon=True).start()
        self.after(200, verificar)

    def limpar_filtros(self):
        self._popular_produtos()
        self._popular_clientes()
        self.tipo_var.set("todos")
        self.cliente_var.set("todos")
        self.campo_data_var.set(DATA_REGISTRO)
        self.data_inicio_var.set("")
        self.data_fim_var.set("")
        self.produto_var.set("todos")
        self.quantidades_reais_var.set(False)
        self._atualizar_estado_filtros()
        self.aplicar_filtros()

    def _popular_produtos(self):
        """Popula o filtro de produto, excluindo caixas (que não aparecem nos registros)."""
        produtos = [p for p in storage.listar_produtos() if p["e_caixa"] != "sim"]
        produtos.sort(key=lambda p: p["nome"].lower())
        self.produto_map = {
            f"{p['nome']} ({p['codigo_barras']})": p["codigo_barras"] for p in produtos
        }
        self.produto_combo.config(values=["todos"] + list(self.produto_map.keys()))
        ajustar_largura_pelo_conteudo(self.produto_combo, minimo=25, maximo=38)

    def _popular_clientes(self):
        """Popula o filtro de cliente com os clientes cadastrados, para casar com o valor exato
        gravado na saída de estoque e nas entradas de Retorno/Troca (evitando divergência de nomes)."""
        clientes = sorted(storage.listar_clientes(), key=lambda c: (c["nome"].lower(), c["unidade"].lower()))
        nomes = [storage.nome_completo_cliente(c) for c in clientes]
        self.cliente_combo.config(values=["todos"] + nomes)
        ajustar_largura_pelo_conteudo(self.cliente_combo, minimo=18, maximo=32)

    def on_toggle_quantidades_reais(self):
        self._atualizar_estado_filtros()
        self.aplicar_filtros()

    def _atualizar_estado_filtros(self):
        desabilitar = self.quantidades_reais_var.get()
        self.tipo_combo.config(state="disabled" if desabilitar else "readonly")
        self.cliente_combo.config(state="disabled" if desabilitar else "readonly")
        self.campo_data_combo.config(state="disabled" if desabilitar else "readonly")
        self.data_inicio_entry.config(state="disabled" if desabilitar else "normal")
        self.data_fim_entry.config(state="disabled" if desabilitar else "normal")

    def _configurar_colunas(self, columns, headers, widths):
        self.tree["columns"] = columns
        for col in columns:
            self.tree.heading(col, text=headers[col])
            anchor = "center" if col in ("tipo", "quantidade") else "w"
            self.tree.column(col, width=widths[col], anchor=anchor)

    def _ao_trocar_campo_data(self):
        # Sem datas preenchidas a troca não muda o resultado: não refaz o filtro à toa.
        if self.data_inicio_var.get().strip() or self.data_fim_var.get().strip():
            self.aplicar_filtros()

    def aplicar_filtros(self):
        if self.quantidades_reais_var.get():
            self._mostrar_quantidades_reais()
        else:
            self._mostrar_movimentos()

    def _mostrar_movimentos(self):
        self._configurar_colunas(COLUNAS_MOVIMENTOS, HEADERS_MOVIMENTOS, WIDTHS_MOVIMENTOS)
        movimentos = storage.listar_movimentos()

        tipo = self.tipo_var.get()
        if tipo != "todos":
            movimentos = [m for m in movimentos if m["tipo"] == tipo]

        cliente = self.cliente_var.get()
        if cliente and cliente != "todos":
            movimentos = [m for m in movimentos if m["cliente"] == cliente]

        data_inicio_iso, data_fim_iso, ok = self._obter_intervalo_datas()
        if not ok:
            return
        if data_inicio_iso or data_fim_iso:
            if self.campo_data_var.get() == DATA_ENTREGA:
                # Só saídas têm data de entrega: entradas (e saídas sem data)
                # ficam de fora quando o intervalo é pela entrega.
                cache = {}

                def data_do_movimento(m):
                    texto = m["data_entrega"]
                    if texto not in cache:
                        cache[texto] = self._data_para_iso(texto.strip()) if texto else None
                    return cache[texto]
            else:
                def data_do_movimento(m):
                    return m["data_hora"][:10]

            def dentro_do_intervalo(m):
                data = data_do_movimento(m)
                return bool(data) and (not data_inicio_iso or data >= data_inicio_iso) and (
                    not data_fim_iso or data <= data_fim_iso)

            movimentos = [m for m in movimentos if dentro_do_intervalo(m)]

        codigo_produto = self.produto_map.get(self.produto_var.get())
        if codigo_produto:
            movimentos = [m for m in movimentos if m["codigo_barras"] == codigo_produto]

        self.tree.delete(*self.tree.get_children())
        self.movimentos_por_item = {}
        for m in movimentos:
            item_id = self.tree.insert("", "end", values=(
                m["data_hora"],
                "Entrada" if m["tipo"] == "entrada" else "Saída",
                m["origem_entrada"],
                m["codigo_barras"],
                m["nome"],
                m["quantidade"],
                m["cliente"],
                m["data_entrega"],
                m["usuario"],
            ))
            self.movimentos_por_item[item_id] = m

    def _mostrar_quantidades_reais(self):
        self._configurar_colunas(COLUNAS_REAIS, HEADERS_REAIS, WIDTHS_REAIS)
        quantidades = storage.calcular_quantidades_reais()

        codigo_produto = self.produto_map.get(self.produto_var.get())
        if codigo_produto:
            quantidades = [q for q in quantidades if q["codigo_barras"] == codigo_produto]

        self.tree.delete(*self.tree.get_children())
        self.movimentos_por_item = {}
        for produto in quantidades:
            self.tree.insert("", "end", values=(
                produto["codigo_barras"], produto["nome"], produto["quantidade"],
            ))

    def exportar_excel(self):
        """Exporta exatamente o que está na tabela agora (após os filtros
        aplicados), seja a lista de movimentos ou as quantidades reais."""
        colunas = self.tree["columns"]
        linhas = self.tree.get_children()
        if not linhas:
            messagebox.showwarning("Atenção", "Não há dados para exportar.")
            return

        quantidades_reais = self.quantidades_reais_var.get()
        sufixo = "quantidades" if quantidades_reais else "movimentos"
        nome_sugerido = f"estoque_{sufixo}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        caminho = filedialog.asksaveasfilename(
            title="Exportar para Excel",
            defaultextension=".xlsx",
            filetypes=[("Planilha Excel", "*.xlsx")],
            initialfile=nome_sugerido,
        )
        if not caminho:
            return

        planilha = Workbook()
        aba = planilha.active
        aba.title = "Quantidades" if quantidades_reais else "Movimentos"
        aba.append([self.tree.heading(col)["text"] for col in colunas])
        for item_id in linhas:
            aba.append(list(self.tree.item(item_id)["values"]))

        try:
            planilha.save(caminho)
        except OSError as exc:
            messagebox.showerror("Erro ao exportar", f"Não foi possível salvar o arquivo:\n{exc}")
            return

        messagebox.showinfo("Sucesso", f"Dados exportados para:\n{caminho}")

    def on_excluir_selecionados(self):
        if self.quantidades_reais_var.get():
            messagebox.showerror(
                "Exclusão",
                "A exclusão só está disponível na lista de entradas e saídas.\n"
                "Desmarque \"Quantidades reais\" para selecionar os registros.",
            )
            return

        selecionados = [self.movimentos_por_item[i] for i in self.tree.selection() if i in self.movimentos_por_item]
        if not selecionados:
            messagebox.showerror(
                "Exclusão",
                "Nenhum registro selecionado.\n"
                "Clique em um registro (ou use Ctrl+clique para selecionar vários) e tente novamente.",
            )
            return

        if not self.controller.require_login():
            return
        if not self.controller.usuario_e_admin():
            messagebox.showerror("Acesso negado", "Apenas administradores podem excluir registros do estoque.")
            return

        dialog = ConfirmarExclusaoDialog(self.controller, selecionados)
        self.wait_window(dialog)
        if not dialog.confirmado:
            return

        excluidos = storage.excluir_movimentos(selecionados, self.controller.usuario_logado)
        sync.sincronizar_em_segundo_plano()
        self.aplicar_filtros()
        messagebox.showinfo("Exclusão", f"{excluidos} registro(s) excluído(s) do estoque.")

    def on_alterar_selecionado(self):
        if self.quantidades_reais_var.get():
            messagebox.showerror(
                "Alteração",
                "A alteração só está disponível na lista de entradas e saídas.\n"
                "Desmarque \"Quantidades reais\" para selecionar o registro.",
            )
            return

        selecionados = [self.movimentos_por_item[i] for i in self.tree.selection() if i in self.movimentos_por_item]
        if len(selecionados) != 1:
            motivo = "Nenhum registro selecionado." if not selecionados else (
                f"{len(selecionados)} registros selecionados."
            )
            messagebox.showerror(
                "Alteração",
                f"{motivo}\nSelecione apenas um registro para alterar.",
            )
            return

        if not self.controller.require_login():
            return
        if not self.controller.usuario_e_admin():
            messagebox.showerror("Acesso negado", "Apenas administradores podem alterar registros do estoque.")
            return

        movimento = selecionados[0]
        dialog = AlterarMovimentoDialog(self.controller, movimento)
        self.wait_window(dialog)
        if dialog.sem_alteracoes:
            messagebox.showinfo("Alteração", "Nenhum dado foi alterado.")
            return
        if dialog.resultado is None:
            return

        alterado = storage.alterar_movimento(
            movimento["tipo"], movimento["uuid"], admin=self.controller.usuario_logado, **dialog.resultado,
        )
        if not alterado:
            messagebox.showerror(
                "Alteração", "O registro não foi encontrado. Ele pode ter sido excluído na última sincronização.",
            )
            self.aplicar_filtros()
            return

        sync.sincronizar_em_segundo_plano()
        self.aplicar_filtros()
        self._selecionar_movimento(movimento["uuid"])
        messagebox.showinfo("Alteração", "Registro alterado com sucesso.")

    def _selecionar_movimento(self, uuid):
        """Seleciona e mostra o registro com esse uuid, se ele ainda estiver
        visível com os filtros atuais."""
        for item_id, m in self.movimentos_por_item.items():
            if m["uuid"] == uuid:
                self.tree.selection_set(item_id)
                self.tree.see(item_id)
                return

    @staticmethod
    def _data_para_iso(data_str):
        try:
            return datetime.strptime(data_str, "%d/%m/%Y").strftime("%Y-%m-%d")
        except ValueError:
            return None

    def _obter_intervalo_datas(self):
        inicio_str = self.data_inicio_var.get().strip()
        fim_str = self.data_fim_var.get().strip()

        inicio_iso = self._data_para_iso(inicio_str) if inicio_str else None
        if inicio_str and inicio_iso is None:
            messagebox.showwarning("Atenção", "Data Inicial inválida. Use o formato DD/MM/AAAA.")
            return None, None, False

        fim_iso = self._data_para_iso(fim_str) if fim_str else None
        if fim_str and fim_iso is None:
            messagebox.showwarning("Atenção", "Data Final inválida. Use o formato DD/MM/AAAA.")
            return None, None, False

        if inicio_iso and fim_iso and fim_iso < inicio_iso:
            messagebox.showwarning("Atenção", "A Data Final não pode ser anterior à Data Inicial.")
            return None, None, False

        return inicio_iso, fim_iso, True

    def on_back_to_menu(self):
        self.controller.show_frame("MainMenu")
