# SIGp no servidor da empresa

Pacote gerado do sistema completo por `empresa/montar-empresa.ps1`. É o fluxo do pacote da entrega (gestão de contas
de provedores: faturas do Gmail, OCR, associação ao local e ao provedor, alertas, IA local e assistente) mais o SIG
(análise gerencial e decisão do gerente), o SIE (visão executiva) e o Dashboard, sem a parte acadêmica, sem o painel
legado e sem nada pessoal (quadro de notas, ordens de serviço, agendas, sistemas de TI).
Acesso só pela rede interna ou VPN: nada fica exposto na internet.

## Teste num computador Windows (como o pacote da entrega, pelo navegador)

1. Copie ou clone esta pasta para o computador (o repositório é privado: `git clone` com o seu login, ou um zip).
2. Clique duas vezes em **Instalar SIGp.cmd**. Ele prepara a máquina (WSL 2, Docker Desktop e PowerShell 7, pulando o
   que já existe), instala com a base fictícia da entrega, pede o seu nome e a sua senha e abre
   `https://sigp.localhost` no navegador. O atalho "SIGp" fica na área de trabalho.
3. Opções antes de rodar (no PowerShell, na pasta): `$env:SIGP_PORTA_HTTPS = '9443'` se a 443 estiver em uso;
   `$env:SIGP_SEM_BASE_FICTICIA = '1'` para começar vazio e importar os dados reais (item 5).

O teste usa um certificado autoassinado; o instalador pede ao Windows para confiar nele só para o seu usuário.
`sigp.localhost` só abre no próprio computador. O servidor da empresa segue os itens abaixo.

## 1. O que a TI precisa preparar

| Item | Mínimo |
|---|---|
| Servidor (VM serve) | 4 vCPU, 12 GB de RAM, 60 GB de disco. Com 8 GB a IA local fica lenta. |
| Sistema | Linux (recomendado: Ubuntu Server 24.04 com Docker Engine e o plugin `docker compose`) ou Windows com Docker (WSL 2). O Docker Desktop não é suportado no Windows Server: nesse caso, uma VM Linux. |
| PowerShell 7 | Linux: pacote `powershell`. Windows: `winget install Microsoft.PowerShell`. |
| Internet de saída | Só na instalação e nas atualizações: imagens do Docker Hub, pacotes Python (pip) e o modelo da IA (~2 GB). Depois, só o Gmail (n8n) usa a internet. |
| DNS interno | Dois nomes para o IP do servidor, por exemplo `sigp.empresa.com.br` (tela) e `n8n.empresa.com.br` (n8n). |
| Firewall | Liberar 443 (e 80, que só redireciona para 443) apenas para a rede interna e a VPN. Nenhuma outra porta. |
| Certificado | O instalador gera um autoassinado. O ideal é a TI emitir um pela CA interna para os dois nomes (ver item 4). |

## 2. Serviços e portas

| Serviço | Para quê | Acesso |
|---|---|---|
| web (nginx) | Tela do SIGp e a API no mesmo endereço; o n8n no domínio dele | 443 e 80 na rede |
| api | API e banco SQLite (pasta `dados/`) | só `127.0.0.1:5001` do servidor |
| n8n | Gmail, triagem, alertas por e-mail, análises do SIG/SIE (WF-05), backup diário | pelo domínio do n8n (os webhooks internos ficam fechados para a rede); `127.0.0.1:5778` do servidor (fora da 5678, que costuma ser de outros n8n; `-PortaN8nLocal` troca) |
| ollama | IA local (qwen2.5:3b) | só rede interna do Docker |
| ocr | Leitura de PDF | só rede interna do Docker |

## 3. Instalar

Copie a pasta do pacote para o servidor (ex.: `/opt/sigp`) e, nela:

```
pwsh -File instalar.ps1 -Dominio sigp.empresa.com.br -DominioN8n n8n.empresa.com.br
```

O instalador gera as chaves (`.env`), o certificado, sobe os containers, baixa o modelo da IA, importa os workflows e
cria o primeiro acesso (a senha é digitada e não aparece). Pode rodar de novo sem perder nada.

## 4. Certificado da empresa

Troque `certs/sigp.crt` e `certs/sigp.key` pelos da CA interna (os dois nomes no certificado) e rode
`docker compose restart web`. Com o certificado da CA da empresa, o navegador não mostra aviso.

## 5. Trazer os dados da máquina atual

Na máquina atual, na pasta do sistema completo: `pwsh -File empresa/exportar-dados.ps1`.
Gera `SIGp-dados-<data>.tar.gz` e o `.sha256`. Leve os dois ao servidor e, na pasta do pacote:

```
pwsh -File importar-dados.ps1 -Arquivo SIGp-dados-<data>.tar.gz
```

Os usuários, perfis e senhas da tela vêm junto. Os dados que estavam no servidor vão para `dados-antes-<data>/`.

## 6. Gmail (mesma conta, endereço novo)

1. No Google Cloud Console, no mesmo cliente OAuth usado hoje, acrescente o endereço de retorno
   `https://n8n.empresa.com.br/rest/oauth2-credential/callback`.
   Se o app estiver como "Testing", o Google desconecta a cada 7 dias: deixe "In production".
2. Abra `https://n8n.empresa.com.br`, entre com o login do n8n e, em Credentials > "Gmail account", cole o Client ID e
   o Client Secret, clique em "Sign in with Google" e autorize.
3. No servidor: `pwsh -File ligar-gmail.ps1`. Em até 5 minutos as faturas aparecem em Notas recebidas.
4. Desligue o Gmail na máquina antiga (lá: `pwsh -File ligar-gmail.ps1 -Desligar`, ou desative o WF-08 no n8n), para
   as duas instalações não lerem os mesmos e-mails.

## 7. Senha dos PDFs protegidos

Ponha as raízes de CNPJ das empresas do grupo no `.env` (`SIGP_PDF_SENHA_CNPJS=12345678,87654321`) e rode
`docker compose up -d api ocr`. Nunca a senha em si.

## 8. Backup

Todo dia às 03:00 o n8n faz um backup verificado do banco em `dados/backups/` (7 diários e 4 semanais).
A TI deve copiar a pasta `dados/` e o arquivo `.env` para fora do servidor (backup da VM ou cópia diária para outro
local). Sem o `.env`, as chaves do cofre não abrem em outro servidor.

## 8b. SIGp particular (cadastros, só leitura)

O SIGp particular lê os cadastros pela VPN em `GET /api/integracao/cadastros`, com chave própria:
1. Configurações > Grupos de permissão: grupo com "Ler os cadastros para o SIGp particular" (e "Ver rede e IPs", se
   o particular deve ter os IPs).
2. Configurações > Usuários e integrações: nova integração nesse grupo; a chave aparece uma vez.
3. No particular, Configurações > SIGp empresa: endereço, chave, "Ver certificado do servidor" e, se a impressão
   digital for a mesma que o `instalar.ps1` mostra no fim ("Certificado: SHA-256 ..."), "Confiar neste servidor".
Trocar `certs/sigp.crt` muda a impressão digital: o particular para de buscar até alguém confirmar a nova.

## 9. Atualizar

Gere o pacote novo na máquina de desenvolvimento, copie por cima da pasta do servidor (sem apagar `.env`, `dados/` e
`certs/`) e rode `docker compose up -d --build`.

## 10. Comandos úteis

```
docker compose ps                 # estado dos serviços
docker compose logs -f api        # registros da API (ou n8n, web, ollama, ocr)
docker compose restart web        # depois de trocar o certificado
docker compose down               # para tudo (os dados ficam)
```
