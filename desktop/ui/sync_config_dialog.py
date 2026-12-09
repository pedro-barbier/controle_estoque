import tkinter as tk
from tkinter import font as tkfont, messagebox

from desktop import inicializacao
from nucleo import sync, sync_config


class SyncConfigDialog(tk.Toplevel):
    """Diálogo modal para configurar o papel desta máquina na sincronização
    (isolada / principal / secundária) e, se secundária, o IP da principal."""

    def __init__(self, parent):
        super().__init__(parent)
        self.resultado_salvo = False
        self._parent = parent

        self.title("Configurar Sincronização")
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.on_cancel)
        self.bind("<Escape>", self.on_cancel)

        config = sync_config.carregar()

        # Botões ficam num frame próprio, fixado embaixo da janela (fora da
        # área rolável), para nunca ficarem cortados em telas pequenas.
        botoes = tk.Frame(self)
        botoes.pack(side="bottom", fill="x", pady=20)
        tk.Button(botoes, text="Salvar", width=10, command=self.on_salvar).pack(side="left", padx=(0, 5))
        tk.Button(botoes, text="Cancelar", width=10, command=self.on_cancel).pack(side="left", padx=(5, 0))
        botoes.pack_configure(anchor="center")

        # Todo o restante do conteúdo fica dentro de um canvas rolável, para
        # o caso de a tela ser menor do que a altura natural do diálogo.
        self._botoes = botoes
        self._canvas = canvas = tk.Canvas(self, highlightthickness=0)
        self._scrollbar = scrollbar = tk.Scrollbar(self, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)

        self._conteudo = conteudo = tk.Frame(canvas)
        self._janela_conteudo = janela_conteudo = canvas.create_window((0, 0), window=conteudo, anchor="nw")

        def _atualizar_scrollregion(event=None):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def _ajustar_largura_conteudo(event):
            canvas.itemconfigure(janela_conteudo, width=event.width)

        conteudo.bind("<Configure>", _atualizar_scrollregion)
        canvas.bind("<Configure>", _ajustar_largura_conteudo)

        title_font = tkfont.Font(size=13, weight="bold")
        tk.Label(conteudo, text="Sincronização entre máquinas", font=title_font).grid(
            row=0, column=0, columnspan=2, padx=20, pady=(20, 5)
        )
        tk.Label(
            conteudo,
            text="Todas as máquinas precisam estar na mesma rede wifi.",
            fg="gray",
        ).grid(row=1, column=0, columnspan=2, padx=20, pady=(0, 15))

        self.papel_var = tk.StringVar(value=config["papel"])
        opcoes = [
            (sync_config.PAPEL_ISOLADO, "Não sincronizar (uso em uma única máquina)"),
            (sync_config.PAPEL_PRINCIPAL, "Principal — grava entradas/saídas de estoque"),
            (sync_config.PAPEL_SECUNDARIA, "Secundária — visualização, conferência e lançamentos"),
        ]
        linha = 2
        for valor, texto in opcoes:
            tk.Radiobutton(
                conteudo, text=texto, variable=self.papel_var, value=valor, command=self._atualizar_campos,
            ).grid(row=linha, column=0, columnspan=2, sticky="w", padx=20)
            linha += 1

        self.frame_principal = tk.Frame(conteudo)
        tk.Label(self.frame_principal, text="Porta do servidor:").grid(row=0, column=0, sticky="e", padx=(0, 5))
        self.porta_servidor_var = tk.StringVar(value=str(config["porta_servidor"]))
        tk.Entry(self.frame_principal, textvariable=self.porta_servidor_var, width=10).grid(
            row=0, column=1, sticky="w"
        )
        self.ip_local_label = tk.Label(self.frame_principal, text="", fg="gray")
        self.ip_local_label.grid(row=1, column=0, columnspan=2, sticky="w", pady=(5, 0))
        self.chave_var = tk.StringVar(value=config["chave"])
        tk.Label(self.frame_principal, text="Chave de acesso (opcional):").grid(
            row=2, column=0, sticky="e", padx=(0, 5), pady=(5, 0)
        )
        tk.Entry(self.frame_principal, textvariable=self.chave_var, width=16).grid(
            row=2, column=1, sticky="w", pady=(5, 0)
        )
        # Com o servidor no Proxmox, todas as máquinas da loja são secundárias:
        # uma segunda principal dividiria as sincronizações entre as duas.
        tk.Label(
            self.frame_principal,
            text="Atenção: se a loja usa o servidor, nenhuma máquina da loja deve ser Principal —\n"
                 "configure todas como Secundária, apontando para o IP do servidor.",
            fg="#b03a2e", justify="left",
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))

        self.frame_secundaria = tk.Frame(conteudo)
        tk.Label(self.frame_secundaria, text="IP da máquina principal:").grid(row=0, column=0, sticky="e", padx=(0, 5))
        self.principal_ip_var = tk.StringVar(value=config["principal_ip"])
        tk.Entry(self.frame_secundaria, textvariable=self.principal_ip_var, width=16).grid(row=0, column=1, sticky="w")
        tk.Label(self.frame_secundaria, text="Porta:").grid(row=1, column=0, sticky="e", padx=(0, 5), pady=(5, 0))
        self.principal_porta_var = tk.StringVar(value=str(config["principal_porta"]))
        tk.Entry(self.frame_secundaria, textvariable=self.principal_porta_var, width=10).grid(
            row=1, column=1, sticky="w", pady=(5, 0)
        )
        tk.Label(self.frame_secundaria, text="Nome desta máquina (opcional):").grid(
            row=2, column=0, sticky="e", padx=(0, 5), pady=(5, 0)
        )
        self.nome_maquina_var = tk.StringVar(value=config["nome_maquina"])
        tk.Entry(self.frame_secundaria, textvariable=self.nome_maquina_var, width=16).grid(
            row=2, column=1, sticky="w", pady=(5, 0)
        )
        tk.Label(self.frame_secundaria, text="Chave de acesso:").grid(
            row=3, column=0, sticky="e", padx=(0, 5), pady=(5, 0)
        )
        tk.Entry(self.frame_secundaria, textvariable=self.chave_var, width=16).grid(
            row=3, column=1, sticky="w", pady=(5, 0)
        )
        tk.Label(
            self.frame_secundaria,
            text="A chave aparece no servidor com: python -m servidor chave",
            fg="gray",
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(2, 0))

        self.frame_principal.grid(row=linha, column=0, columnspan=2, padx=20, pady=(10, 0), sticky="w")
        self.frame_secundaria.grid(row=linha, column=0, columnspan=2, padx=20, pady=(10, 0), sticky="w")
        linha += 1

        # Fica fora de frame_principal/frame_secundaria: vale para qualquer papel.
        self.iniciar_com_windows_var = tk.BooleanVar(value=inicializacao.esta_ativo())
        if inicializacao.disponivel():
            tk.Checkbutton(
                conteudo, text="Iniciar automaticamente com o Windows (já na bandeja)",
                variable=self.iniciar_com_windows_var,
            ).grid(row=linha, column=0, columnspan=2, sticky="w", padx=20, pady=(15, 0))
            linha += 1

        self.status_label = tk.Label(conteudo, text="", fg="red")
        self.status_label.grid(row=linha, column=0, columnspan=2, pady=(10, 20))
        linha += 1

        self._atualizar_campos()

        self.transient(parent)
        self.grab_set()

    def _ajustar_tamanho(self):
        """Redimensiona a janela (e mostra/esconde a barra de rolagem) de
        acordo com o conteúdo atualmente visível, sem nunca deixar os
        botões Salvar/Cancelar fora da tela."""
        canvas, scrollbar, conteudo, botoes = self._canvas, self._scrollbar, self._conteudo, self._botoes

        canvas.pack_forget()
        scrollbar.pack_forget()
        self.update_idletasks()

        largura = max(conteudo.winfo_reqwidth(), 480)
        altura_conteudo = conteudo.winfo_reqheight()
        altura_botoes = botoes.winfo_reqheight()
        tela_largura, tela_altura = self.winfo_screenwidth(), self.winfo_screenheight()

        altura_maxima_janela = tela_altura - 60
        altura_janela = min(altura_conteudo + altura_botoes, altura_maxima_janela)
        altura_canvas = altura_janela - altura_botoes

        if altura_conteudo > altura_canvas:
            scrollbar.pack(side="right", fill="y")
        canvas.configure(width=largura, height=altura_canvas)
        canvas.pack(side="left", fill="both", expand=True)

        parent = self._parent
        x = parent.winfo_rootx() + (parent.winfo_width() - largura) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - altura_janela) // 2
        x = max(0, min(x, tela_largura - largura))
        y = max(0, min(y, tela_altura - altura_janela))
        self.geometry(f"{largura}x{altura_janela}+{x}+{y}")

    def _atualizar_campos(self):
        papel = self.papel_var.get()
        self.frame_principal.grid_remove()
        self.frame_secundaria.grid_remove()
        if papel == sync_config.PAPEL_PRINCIPAL:
            ip = sync.obter_ip_local()
            self.ip_local_label.config(text=f"IP desta máquina: {ip}  (informe esse IP nas máquinas secundárias)")
            self.frame_principal.grid()
        elif papel == sync_config.PAPEL_SECUNDARIA:
            self.frame_secundaria.grid()
        self._ajustar_tamanho()

    def on_salvar(self, event=None):
        papel = self.papel_var.get()
        try:
            porta_servidor = int(self.porta_servidor_var.get())
            principal_porta = int(self.principal_porta_var.get())
        except ValueError:
            self.status_label.config(text="Porta inválida — use apenas números.")
            return

        if papel == sync_config.PAPEL_SECUNDARIA and not self.principal_ip_var.get().strip():
            self.status_label.config(text="Informe o IP da máquina principal.")
            return

        nova_config = {
            "papel": papel,
            "porta_servidor": porta_servidor,
            "principal_ip": self.principal_ip_var.get().strip(),
            "principal_porta": principal_porta,
            "nome_maquina": self.nome_maquina_var.get().strip(),
            "chave": self.chave_var.get().strip(),
        }
        mudou_sync = nova_config != {chave: sync_config.carregar().get(chave) for chave in nova_config}

        if inicializacao.disponivel():
            try:
                inicializacao.definir(self.iniciar_com_windows_var.get())
            except OSError as exc:
                self.status_label.config(text=f"Não foi possível alterar a inicialização com o Windows: {exc}")
                return

        sync_config.salvar(nova_config)
        self.resultado_salvo = True
        mensagem = "Configuração salva."
        if mudou_sync:
            # Fechar a janela só esconde o programa na bandeja — reiniciar exige sair por lá.
            mensagem += (
                "\n\nPara aplicar a mudança na sincronização, encerre o programa pelo ícone da "
                "bandeja (botão direito → Sair) e abra-o novamente."
            )
        messagebox.showinfo("Sincronização", mensagem, parent=self)
        self.destroy()

    def on_cancel(self, event=None):
        self.destroy()
