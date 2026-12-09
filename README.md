# Controle de Estoque — Porto dos Cafés

Controle de entradas e saídas de estoque de café, com sincronização entre as
máquinas da loja pela rede interna.

## Estrutura

```
nucleo/     Código compartilhado, sem interface: banco SQLite (db.py), regras
            (storage.py) e sincronização entre máquinas (sync.py, sync_config.py).
desktop/    Versão gráfica (Tkinter) usada nas máquinas da loja, com ícone na
            bandeja e build do executável Windows (build_windows.bat).
servidor/   Versão de linha de comando, que roda como máquina principal num
            servidor (container Ubuntu no Proxmox).
tests/      Testes automatizados.
docs/       Instruções de instalação de cada versão.
```

As duas versões usam o mesmo `nucleo/` e o mesmo formato de banco.

## Rodando a partir do código

Sempre a partir da raiz do repositório:

```bash
python -m desktop      # versão gráfica (precisa de desktop/requirements.txt)
python -m servidor     # versão servidor (só biblioteca padrão do Python)
```

Em desenvolvimento, os dados ficam em `data/estoque.db` na raiz do repositório.

## Instalação

- Máquinas da loja (Windows): [docs/DEPLOY-desktop.md](docs/DEPLOY-desktop.md)
- Servidor (máquina principal, container Ubuntu no Proxmox):
  [docs/DEPLOY-servidor.md](docs/DEPLOY-servidor.md)

## Sincronização

Uma máquina principal (o servidor) guarda o estoque de referência; as máquinas
da loja são secundárias, enviam seus lançamentos logo após cada gravação e
recebem de volta o estoque completo. Entradas, saídas, usuários, produtos e
clientes vão nos dois sentidos; em conflito vale a alteração mais recente.
A principal só aceita máquinas na mesma versão do protocolo e com a chave de
acesso configurada, e não sincroniza com o banco vazio.

## Testes

```bash
python -m unittest discover -s tests -t .
```
