# Instalação do servidor (máquina principal no Proxmox)

A versão servidor (`python -m servidor`) faz o papel de **máquina principal**:
fica ligada 24 horas, recebe os lançamentos de todas as máquinas da loja e
devolve a elas o estoque completo. Não tem interface gráfica: é operada pela
linha de comando, dentro de um container Ubuntu no Proxmox.

Com o servidor no ar, **todas as máquinas da loja passam a ser Secundárias**,
apontando para o IP do servidor. Não deve existir nenhuma outra máquina
configurada como Principal.

O servidor usa só a biblioteca padrão do Python 3 (3.8 ou mais novo) — não
precisa instalar nada com `pip`.

> **Importante:** atualize o programa em **todas** as máquinas da loja junto
> com a instalação do servidor. Máquinas em versões diferentes recusam
> sincronizar entre si (aparece a mensagem pedindo para atualizar o programa).

## 1. Container

No Proxmox, crie um container (CT) com um template Ubuntu (22.04 ou 24.04).
1 núcleo, 512 MB de RAM e 4 GB de disco são mais que suficientes.

**IP fixo:** as máquinas da loja guardam o IP do servidor, então ele não pode
mudar. Escolha um dos dois:

- na aba **Network** do container, troque IPv4 de DHCP para **Static** e
  informe um IP livre da rede da loja (ex.: `192.168.15.10/24`) e o gateway
  (o IP do roteador); ou
- deixe em DHCP e crie uma **reserva de DHCP** no roteador para o endereço
  MAC do container.

Dentro do container, como root:

```bash
apt update && apt install -y python3 git tmux
# Fuso horário: as datas dos lançamentos e o horário do backup usam o relógio do servidor.
ln -sf /usr/share/zoneinfo/America/Sao_Paulo /etc/localtime
echo "America/Sao_Paulo" > /etc/timezone
date   # confira se mostra o horário de Brasília
```

## 2. Programa e pasta de dados

```bash
git clone https://github.com/pedro-barbier/controle_estoque.git /opt/controle_estoque
useradd --system --create-home --shell /bin/bash estoque
mkdir -p /var/lib/controle-estoque
chown estoque:estoque /var/lib/controle-estoque
```

O programa fica em `/opt/controle_estoque` e os dados (banco, configuração,
backups) em `/var/lib/controle-estoque`. Para todos os comandos do servidor
usarem sempre essa pasta, defina a variável de ambiente para o usuário
`estoque`:

```bash
echo 'export CONTROLE_ESTOQUE_DADOS=/var/lib/controle-estoque' >> /home/estoque/.bashrc
```

Todos os comandos a partir daqui são executados como o usuário `estoque`,
dentro de `/opt/controle_estoque`:

```bash
su - estoque
cd /opt/controle_estoque
```

## 3. Trazer os dados da máquina principal atual

O servidor **precisa começar com uma cópia do banco da principal atual** —
é ela que tem o histórico completo da loja. Um servidor com o banco vazio
recusa as sincronizações (para não apagar o histórico das caixas).

1. Na máquina principal atual (Windows), encerre o programa pelo ícone da
   bandeja (botão direito → **Sair**) e peça para ninguém lançar nada nas
   outras máquinas até o fim da migração.
2. Copie o arquivo `C:\ControleEstoqueCafe\data\estoque.db` para o container.
   Duas formas:
   - pelo host do Proxmox, depois de copiar o arquivo para ele:
     `pct push <ID do container> estoque.db /var/lib/controle-estoque/estoque.db`
   - ou, com o SSH instalado no container (`apt install -y openssh-server`),
     direto do Windows (PowerShell):
     `scp C:\ControleEstoqueCafe\data\estoque.db root@192.168.15.10:/var/lib/controle-estoque/`
3. Acerte o dono do arquivo (como root):
   `chown estoque:estoque /var/lib/controle-estoque/estoque.db`

Copie **só** o `estoque.db` — não o `sync_config.json`: o servidor cria a
própria configuração.

O banco é atualizado sozinho para a versão nova na primeira vez que o
servidor o abre. Os usuários e senhas da loja vêm junto com ele.

**Loja nova, sem dados em nenhuma máquina:** pule esta etapa, crie o primeiro
administrador (próxima etapa) e inicie com
`python3 -m servidor iniciar --permitir-banco-vazio` só na primeira vez.

## 4. Usuários

Os usuários vêm do banco copiado. Para conferir ou criar um administrador:

```bash
python3 -m servidor usuarios listar
python3 -m servidor usuarios criar Fulano --cargo administrador   # pede a senha
```

Outros comandos: `usuarios senha NOME`, `usuarios cargo NOME CARGO` e
`usuarios remover NOME`. Os cargos são:

| Cargo | Pode |
|---|---|
| `comum` | registrar entradas e saídas do estoque |
| `gerenciador` | também cadastrar e remover produtos e clientes |
| `administrador` | também gerenciar usuários, alterar e excluir registros e resetar o estoque |

Os cargos também podem ser trocados pela tela **Usuários** do programa, em
qualquer máquina, por um administrador.

## 5. Rodando o servidor

Escolha **uma** das duas formas abaixo (não as duas ao mesmo tempo — a
segunda acusa que o servidor já está rodando).

### Com tmux

```bash
tmux new -s estoque
python3 -m servidor iniciar
```

O servidor mostra o IP, a porta e a **chave de acesso** (gerada na primeira
vez), e depois uma linha a cada sincronização. Para sair do tmux deixando o
servidor rodando: `Ctrl+B` e depois `D`. Para voltar a ver o servidor:
`tmux attach -t estoque`. Para encerrá-lo: `Ctrl+C` dentro do tmux.

O tmux **não** volta sozinho se o container reiniciar — depois de um
reinício, abra-o de novo com os comandos acima.

### Com systemd (sobe sozinho com o container)

Como root:

```bash
cp /opt/controle_estoque/servidor/controle-estoque.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now controle-estoque
journalctl -u controle-estoque -f     # acompanha o que o servidor mostra (Ctrl+C sai)
```

Reiniciar: `systemctl restart controle-estoque`. Parar: `systemctl stop controle-estoque`.

### Conferindo

```bash
python3 -m servidor status
```

Mostra se o servidor está no ar, a chave de acesso, o tamanho do banco, os
backups e a última sincronização de cada máquina da loja.

## 6. Firewall

As máquinas da loja precisam alcançar a porta **8765** (TCP) do container.
Se o firewall do Proxmox estiver ativo para o container, libere essa porta
para a rede da loja. Se usar o `ufw` dentro do container:

```bash
ufw allow from 192.168.15.0/24 to any port 8765 proto tcp
```

(troque `192.168.15.0/24` pela faixa da rede da loja). O servidor é feito para
a rede interna: **não** exponha essa porta para a internet. Para acesso de
fora da loja, o caminho é uma VPN (Tailscale ou WireGuard), não abrir a porta
no roteador.

## 7. Apontando as máquinas da loja para o servidor

Em **cada** máquina da loja, inclusive a que era a principal:

1. Atualize o programa para a versão nova.
2. Abra **Configurar Sincronização** (pede login).
3. Selecione **Secundária**.
4. Informe o **IP do servidor**, a porta `8765` e a **chave de acesso**
   (mostrada ao iniciar o servidor, ou com `python3 -m servidor chave`).
5. Dê um nome à máquina (ex.: "Caixa 1") — ele aparece no `status` do servidor.
6. Salve e reinicie o programa (botão direito no ícone da bandeja → **Sair**,
   e abra de novo).
7. Clique em **Sincronizar Agora** e confira se aparece "Sincronizado com sucesso".

Na antiga principal, o histórico continua igual: ela passa a receber do
servidor a mesma cópia que foi levada para ele.

Para trocar a chave (por exemplo, se alguém de fora a descobriu):
`python3 -m servidor chave --nova` — vale na hora, e cada máquina da loja
precisa receber a chave nova em Configurar Sincronização.

## 8. Backups

O servidor faz um backup automático por dia em
`/var/lib/controle-estoque/backups/` (`estoque-auto-AAAA-MM-DD.db`) e guarda
os **7 últimos**. Para um backup na hora (antes de uma atualização, por
exemplo): `python3 -m servidor backup`. Os backups manuais
(`estoque-manual-...db`) não são apagados automaticamente.

Esses backups ficam no mesmo disco do container. Para não perder tudo se o
disco falhar, configure também o backup do container no Proxmox
(**Datacenter → Backup**) para outro armazenamento.

**Restaurando um backup:** pare o servidor, copie o backup por cima do banco
e inicie de novo:

```bash
cp /var/lib/controle-estoque/backups/estoque-auto-2026-12-08.db /var/lib/controle-estoque/estoque.db
```

As máquinas da loja recebem o estado restaurado na próxima sincronização.
**Atenção:** os lançamentos que chegaram ao servidor depois daquele backup
se perdem (as caixas também passam a ter o estado restaurado) — anote-os
antes, pela tela Visualizar Estoque de uma das caixas, para lançá-los de novo.

## 9. Atualizando o programa

Atualize o servidor e todas as máquinas da loja juntos:

```bash
python3 -m servidor backup
git -C /opt/controle_estoque pull
# depois reinicie o servidor (Ctrl+C e iniciar de novo no tmux, ou systemctl restart)
```
