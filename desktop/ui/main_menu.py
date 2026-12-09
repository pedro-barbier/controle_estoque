import tkinter as tk
from tkinter import font as tkfont, messagebox

from nucleo import storage, sync, sync_config
from desktop.ui.sync_config_dialog import SyncConfigDialog


class MainMenu(tk.Frame):
    FRAMES_GERENCIADOR = {"RegistrarProdutoFrame", "RemoverProdutoFrame", "ClientesFrame"}

    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller

        title_font = tkfont.Font(size=18, weight="bold")
        tk.Label(self, text="Controle de Estoque - Porto dos Cafés", font=title_font).pack(pady=(30, 5))

        status_frame = tk.Frame(self)
        status_frame.pack(pady=(0, 15))
        self.usuario_label = tk.Label(status_frame, text="", fg="gray")
        self.usuario_label.pack(side="left", padx=(0, 10))
        self.trocar_usuario_button = tk.Button(status_frame, text="Entrar", command=self.on_trocar_usuario)
        self.trocar_usuario_button.pack(side="left")

        sync_frame = tk.Frame(self)
        sync_frame.pack(pady=(0, 15))
        self.sync_status_label = tk.Label(sync_frame, text="", fg="gray")
        self.sync_status_label.pack(side="left", padx=(0, 10))
        self.sync_button = tk.Button(sync_frame, text="Sincronizar Agora", command=self.on_sincronizar)
        self.sync_button.pack(side="left", padx=(0, 5))
        tk.Button(sync_frame, text="Configurar Sincronização", command=self.on_configurar_sync).pack(side="left")

        # Os botões de cadastro de produtos e clientes só aparecem para
        # gerenciadores e administradores (controle_estoque-dem.3), em
        # qualquer máquina. Todos ficam criados e são mostrados/escondidos em
        # _atualizar_visibilidade, na ordem abaixo, conforme o usuário logado.
        btn_font = tkfont.Font(size=12)
        self.botoes_menu_frame = tk.Frame(self)
        self.botoes_menu_frame.pack()
        self.botoes_menu = []
        for texto, frame_name in [
            ("Registrar Produto", "RegistrarProdutoFrame"),
            ("Remover Produto", "RemoverProdutoFrame"),
            ("Gerenciar Clientes", "ClientesFrame"),
            ("Registrar para Estoque", "EntradaEstoqueFrame"),
            ("Remover do Estoque", "SaidaEstoqueFrame"),
            ("Visualizar Estoque", "VisualizarEstoqueFrame"),
        ]:
            botao = tk.Button(
                self.botoes_menu_frame, text=texto, font=btn_font, width=30, height=2,
                command=lambda f=frame_name: controller.show_frame(f),
            )
            self.botoes_menu.append((botao, frame_name in self.FRAMES_GERENCIADOR))

        # Botões visíveis só para administradores (controle_estoque-adm). Ficam
        # sempre criados, mas escondidos/mostrados em _atualizar_visibilidade,
        # já que o status de admin do usuário logado só é conhecido em tempo de
        # execução (e muda quando alguém troca de usuário).
        self.admin_frame = tk.Frame(self)
        self.admin_frame.pack(pady=(20, 8))
        self.usuarios_button = tk.Button(
            self.admin_frame, text="Usuários", font=btn_font, width=30, height=2,
            command=lambda: controller.show_frame("UsuariosFrame"),
        )
        self.reset_button = tk.Button(
            self.admin_frame, text="Resetar Estoque", font=btn_font, width=30, height=2,
            fg="white", bg="#b03a2e", activeforeground="white", activebackground="#922b21",
            command=self.on_reset_estoque,
        )

        tk.Button(self, text="Fechar", command=controller.on_fechar_janela).pack(pady=20)

    def on_show(self):
        self._atualizar_status_usuario()
        self._atualizar_status_sync()
        self._atualizar_visibilidade()

    def _atualizar_visibilidade(self):
        e_gerenciador = self.controller.usuario_e_gerenciador()
        for botao, so_gerenciador in self.botoes_menu:
            botao.pack_forget()
            if e_gerenciador or not so_gerenciador:
                botao.pack(pady=8)

        e_admin = self.controller.usuario_e_admin()
        self.usuarios_button.pack_forget()
        self.reset_button.pack_forget()
        if e_admin:
            self.usuarios_button.pack(pady=(0, 8))
        if e_admin:
            self.reset_button.pack(pady=(0, 8))

    def _atualizar_status_usuario(self):
        nome = self.controller.usuario_logado
        if nome:
            cargo = next(
                (storage.cargo_do_usuario(u) for u in storage.listar_usuarios() if u["usuario"] == nome),
                storage.CARGO_COMUM,
            )
            texto = f"Usuário logado: {nome} ({storage.NOMES_CARGOS[cargo]})"
        else:
            texto = "Nenhum usuário logado"
        self.usuario_label.config(text=texto)
        self.trocar_usuario_button.config(text="Trocar Usuário" if nome else "Entrar")

    def _atualizar_status_sync(self):
        config = sync_config.carregar()
        papel = config["papel"]
        if papel == sync_config.PAPEL_ISOLADO:
            self.sync_status_label.config(text="Sincronização: desativada (uso em uma única máquina)", fg="gray")
            self.sync_button.config(state="disabled")
            return

        self.sync_button.config(state="normal")
        if papel == sync_config.PAPEL_PRINCIPAL:
            self.sync_status_label.config(
                text=f"Servidor de sincronização ativo (porta {config['porta_servidor']})", fg="gray"
            )
            self.sync_button.config(state="disabled")
            return

        status = sync.status_atual()
        if status["quando"] is None:
            self.sync_status_label.config(text="Ainda não sincronizado nesta sessão.", fg="gray")
        else:
            hora = status["quando"].strftime("%H:%M:%S")
            if status["ok"]:
                self.sync_status_label.config(text=f"Sincronizado às {hora}.", fg="gray")
            else:
                self.sync_status_label.config(text=f"Falha ao sincronizar às {hora}: {status['mensagem']}", fg="red")

    def on_sincronizar(self):
        config = sync_config.carregar()
        self.sync_button.config(state="disabled")
        self.sync_status_label.config(text="Sincronizando...", fg="gray")
        self.update_idletasks()
        try:
            resumo = sync.sincronizar_e_registrar(config["principal_ip"], config["principal_porta"])
        except sync.ErroSincronizacao as exc:
            messagebox.showerror("Sincronização", str(exc))
        else:
            messagebox.showinfo(
                "Sincronização",
                "Sincronizado com sucesso.\n\n"
                f"Enviado: {resumo['entradas_enviadas']} entrada(s), {resumo['saidas_enviadas']} saída(s).\n"
                f"Total no estoque: {resumo['total_produtos']} produto(s), "
                f"{resumo['total_entradas']} entrada(s), {resumo['total_saidas']} saída(s).",
            )
        finally:
            self._atualizar_status_sync()

    def on_configurar_sync(self):
        if not self.controller.require_login():
            return
        dialog = SyncConfigDialog(self.controller)
        self.wait_window(dialog)
        self._atualizar_status_sync()

    def on_trocar_usuario(self):
        """Entra (ou troca de usuário) na hora, para os botões do cargo aparecerem."""
        self.controller.usuario_logado = None
        self.controller.require_login()
        self._atualizar_status_usuario()
        self._atualizar_visibilidade()

    def on_reset_estoque(self):
        if not self.controller.require_login():
            return
        if not self.controller.usuario_e_admin():
            messagebox.showerror("Acesso negado", "Apenas administradores podem resetar o estoque.")
            self._atualizar_visibilidade()
            return
        config = sync_config.carregar()
        secundaria = config["papel"] == sync_config.PAPEL_SECUNDARIA
        if secundaria:
            # O reset exclui os registros que esta máquina conhece: antes,
            # busca os mais recentes da principal para não deixar nenhum de fora.
            try:
                sync.sincronizar_e_registrar(config["principal_ip"], config["principal_porta"])
            except sync.ErroSincronizacao as exc:
                messagebox.showerror(
                    "Resetar Estoque",
                    f"Não foi possível sincronizar com a máquina principal antes do reset:\n{exc}\n\n"
                    "O estoque não foi resetado. Tente de novo quando a principal estiver acessível.",
                )
                self._atualizar_status_sync()
                return
        if not messagebox.askyesno(
            "Resetar Estoque",
            "Isso vai apagar TODO o histórico de entradas e saídas do estoque, em todas as "
            "máquinas (as quantidades em estoque voltarão a zero). Os produtos e clientes "
            "cadastrados serão mantidos.\n\nEsta ação não pode ser desfeita. Deseja continuar?",
            icon="warning",
        ):
            return
        excluidos = storage.resetar_estoque(self.controller.usuario_logado)
        mensagem = f"O histórico de entradas e saídas foi apagado ({excluidos} registro(s))."
        if secundaria:
            try:
                sync.sincronizar_e_registrar(config["principal_ip"], config["principal_porta"])
            except sync.ErroSincronizacao as exc:
                mensagem += (
                    f"\n\nNão foi possível enviar o reset à máquina principal agora ({exc}). "
                    "Ele será enviado na próxima sincronização."
                )
            self._atualizar_status_sync()
        messagebox.showinfo("Estoque resetado", mensagem)
