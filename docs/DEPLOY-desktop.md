# Gerando o executável (Windows)

O aplicativo é escrito em Python (Tkinter), com poucas dependências
externas (listadas em `desktop/requirements.txt`) para rodar. O único passo extra
é empacotá-lo em um `.exe` com o PyInstaller, o que precisa ser feito **em
uma máquina Windows** (não é possível gerar um `.exe` funcional a partir
do Linux).

## 1. Pré-requisitos na máquina Windows

- Python 3.10+ instalado (baixe em https://python.org/downloads — marque a
  opção "Add python.exe to PATH" durante a instalação).

## 2. Gerar o executável

1. Copie a pasta inteira do projeto para a máquina Windows.
2. Dê dois cliques em `desktop\build_windows.bat` (ou rode-o em um terminal).
3. Aguarde — ele instala o PyInstaller e gera o executável.
4. O resultado fica em `dist\ControleEstoqueCafe.exe`, na raiz do projeto.

## 3. Instalar na loja (ícone na área de trabalho)

1. Crie uma pasta fixa para o programa, por exemplo
   `C:\ControleEstoqueCafe\`.
2. Copie **apenas** o arquivo `dist\ControleEstoqueCafe.exe` para essa
   pasta.
3. Clique com o botão direito no `.exe` → **Enviar para** → **Área de
   trabalho (criar atalho)**.
4. Pronto — o dia a dia é dar dois cliques nesse ícone.

Na primeira execução, o programa cria automaticamente uma pasta `data`
dentro de `C:\ControleEstoqueCafe\` (do lado do `.exe`), com um único
arquivo de banco de dados `estoque.db`. **Essa pasta guarda todo o
histórico da loja — não delete nem mova o `.exe` para fora dela**, ou o
programa vai começar do zero.

Se a máquina já tinha uma instalação anterior baseada em CSV (`produtos.csv`,
`entradas_estoque.csv`, etc.), a primeira execução da versão atualizada
migra esses dados automaticamente para `estoque.db` — sem nenhum passo
manual — e renomeia os CSVs originais para `.csv.bak` (guardados na mesma
pasta `data`, como backup; nada é apagado).

Para migrar os dados para outra máquina, basta copiar a pasta
`C:\ControleEstoqueCafe\` inteira (executável + pasta `data`, agora com um
único arquivo `estoque.db` em vez de vários `.csv`).

## 4. O programa fica na bandeja do sistema

Fechar a janela (no **X** ou no botão **Fechar**) **não encerra** o
programa: ele continua rodando escondido, com o ícone na bandeja do sistema
(perto do relógio — se não aparecer, clique na setinha **^** ao lado dos
ícones). Isso é o que permite que a máquina principal continue atendendo as
secundárias mesmo sem a janela aberta.

- **Reabrir a janela:** clique (ou dê dois cliques) no ícone da bandeja, ou
  simplesmente abra o atalho da área de trabalho de novo — o programa não
  abre uma segunda cópia, só mostra a janela que já estava rodando.
- **Encerrar de vez:** clique com o botão direito no ícone → **Sair
  (encerrar completamente)**. Na máquina principal, o programa avisa que as
  secundárias deixarão de sincronizar enquanto ele estiver fechado.
- Ao fechar a janela, o usuário logado é deslogado — a próxima ação que
  exigir usuário pede login de novo.
- **Iniciar com o Windows:** em **Configurar Sincronização**, marque
  "Iniciar automaticamente com o Windows" para o programa abrir sozinho, já
  na bandeja, sempre que o computador for ligado. Recomendado na máquina
  principal.

## 5. Aviso do Windows ao abrir pela primeira vez

Como o executável não tem uma assinatura digital paga, o Windows
Defender SmartScreen pode mostrar um aviso "Windows protegeu o
computador" na primeira execução. Isso é esperado para qualquer programa
não assinado, não é um problema do aplicativo. Para abrir:

1. Clique em **Mais informações**.
2. Clique em **Executar assim mesmo**.

Isso só aparece uma vez por máquina.

## 6. Solução de problemas

**Erro faltando `tcl90.dll` / `tk90.dll` (ou `tcl86t.dll` / `tk86t.dll`)
ao gerar ou abrir o executável:** significa que o PyInstaller não
encontrou as bibliotecas do Tcl/Tk da sua instalação do Python. Isso é
raro em instalações padrão do python.org, mas se acontecer:

1. Localize os arquivos `tcl9*.dll`/`tk9*.dll` (ou `tcl86t.dll`/`tk86t.dll`
   dependendo da versão do Python) dentro da pasta `DLLs` da sua
   instalação do Python.
2. Rode o build manualmente adicionando-os:
   ```
   python -m PyInstaller --onefile --windowed --name ControleEstoqueCafe --paths . ^
     --icon desktop\icon.png --add-data "desktop\icon.png;." --hidden-import pystray._win32 ^
     --add-binary "C:\Caminho\Para\Python\DLLs\tcl90.dll;." ^
     --add-binary "C:\Caminho\Para\Python\DLLs\tk90.dll;." ^
     desktop\__main__.py
   ```

**Antivírus da loja bloqueia ou apaga o `.exe`:** executáveis gerados
pelo PyInstaller às vezes são sinalizados por falso-positivo (comum em
antivírus mais agressivos). Adicione uma exceção para a pasta
`C:\ControleEstoqueCafe\` no antivírus.

## 7. Sincronizando várias máquinas pelo wifi da loja

O programa suporta ter uma máquina **Principal** (onde as entradas/saídas de
estoque são registradas) e outras máquinas **Secundárias** na mesma rede
wifi, usadas para visualizar/conferir o estoque e também podem registrar
lançamentos, que são enviados para a principal ao sincronizar.

Isso é opcional — se a loja usa só uma máquina, não precisa configurar nada
(fica no modo padrão "Não sincronizar").

**Se a loja usa o servidor no Proxmox** (ver
[DEPLOY-servidor.md](DEPLOY-servidor.md)), ele é a principal: pule a seção
"Na máquina Principal" e configure **todas** as máquinas da loja como
Secundárias, apontando para o IP do servidor.

### Na máquina Principal

1. Abra o programa, clique em **Configurar Sincronização** (pede login).
2. Selecione **Principal** e confirme a porta (padrão `8765` — só mude se
   já usar essa porta para outra coisa).
3. Anote o **IP desta máquina**, mostrado na tela (algo como
   `192.168.15.48`) — vai ser usado para configurar as secundárias.
   Opcionalmente, defina uma **chave de acesso**: as secundárias só
   sincronizam se informarem a mesma chave.
4. Salve e reinicie o programa (botão direito no ícone da bandeja → **Sair**,
   e abra de novo).
5. Na primeira vez, o **Firewall do Windows** deve perguntar se permite o
   programa receber conexões na rede — clique em **Permitir acesso**
   (redes privadas/domésticas). Se isso for negado sem querer, as
   secundárias não conseguem sincronizar; para corrigir, procure
   "Permitir um aplicativo pelo Firewall do Windows" no menu Iniciar e
   marque o `ControleEstoqueCafe.exe`.

### Em cada máquina Secundária

1. Abra o programa, clique em **Configurar Sincronização** (pede login).
2. Selecione **Secundária**.
3. Informe o **IP da máquina principal** (anotado no passo acima), a
   porta (`8765`, se não foi trocada) e a **chave de acesso** (a definida na
   principal; no servidor, aparece com `python3 -m servidor chave`).
4. Opcionalmente, dê um nome a essa máquina (ex.: "Caixa 2") — aparece no
   histórico de movimentações para identificar de onde veio cada
   lançamento.
5. Salve e reinicie o programa (botão direito no ícone da bandeja → **Sair**,
   e abra de novo).

A partir daí, cada máquina secundária sincroniza automaticamente ao abrir,
logo depois de cada lançamento, cadastro, alteração ou exclusão, ao abrir a
tela **Visualizar Estoque** (que avisa se conseguiu buscar os registros mais
recentes), ao fechar a janela, a cada 5 minutos enquanto o programa estiver
rodando (mesmo só na bandeja) e ao encerrar o programa, e também a qualquer
momento pelo botão **Sincronizar Agora** no menu principal. Se a máquina principal estiver
desligada ou fora da rede no momento, a sincronização falha silenciosamente
(ou mostra o erro, se veio do botão) e o programa continua funcionando
normalmente com os dados que já tinha — nada é perdido, só fica pendente de
envio até a próxima sincronização bem-sucedida.

**Importante:** todas as máquinas precisam estar na mesma rede wifi/local
para se enxergarem. Isso não funciona pela internet.

Todas as máquinas precisam estar na **mesma versão** do programa: uma máquina
desatualizada é recusada na sincronização, com uma mensagem pedindo para
atualizar. Ao trocar de versão, atualize todas juntas.

### Cargos dos usuários

| Cargo | Pode |
|---|---|
| Comum | registrar entradas e saídas do estoque |
| Gerenciador(a) | também cadastrar e remover produtos e clientes, em qualquer máquina |
| Administrador(a) | também gerenciar usuários (tela **Usuários**), alterar e excluir registros e resetar o estoque |

Os botões de cada cargo só aparecem depois do login (botão **Entrar** no
menu principal). Usuários, cargos, produtos e clientes também sincronizam
entre as máquinas.

## Testando no Linux (opcional, só para desenvolvimento)

`desktop/build_linux.sh` gera um executável equivalente para Linux — útil para
testar mudanças rapidamente sem precisar de uma máquina Windows. Ele não
é o artefato final para a loja.
