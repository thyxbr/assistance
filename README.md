# Assistente pessoal

Um assistente pessoal para qualquer assunto: conversa com você pelo terminal, lembra das conversas, pesquisa na internet e olha pela webcam. Projetos são opcionais e servem para separar assuntos longos. Esta é a etapa 1: o "cérebro", ainda sem voz.

Ele tem duas partes:

- **O cérebro** (`assistente-cerebro`) guarda a memória e fala com o Claude. Fica rodando num terminal.
- **O terminal** (`assistente`) é onde você conversa. Ele manda suas mensagens para o cérebro.

Seus dados ficam em `%LOCALAPPDATA%\Assistente`, fora do OneDrive.

## Instalação

Faça isso uma vez só. Todos os comandos são para o PowerShell.

### 1. Python 3.12

Baixe em [python.org](https://www.python.org/downloads/) a versão 3.12 para Windows. Na instalação, marque **Add python.exe to PATH**.

Para conferir, abra um PowerShell novo e rode:

```powershell
py -3.12 --version
```

### 2. Ollama e o modelo de memória

O Ollama roda no seu PC o modelo que entende o significado das frases. Baixe em [ollama.com](https://ollama.com/download) e instale. Depois, com o Ollama aberto (ele fica no canto do relógio), baixe o modelo:

```powershell
ollama pull embeddinggemma
```

São cerca de 600 MB. Depois disso, ele roda sem internet e sem custo.

### 3. O ambiente do assistente

O ambiente é uma pasta com um Python só do assistente. Crie e instale, de dentro da pasta do projeto:

```powershell
py -3.12 -m venv "$env:LOCALAPPDATA\Assistente\venv"
```

```powershell
& "$env:LOCALAPPDATA\Assistente\venv\Scripts\python.exe" -m pip install -e ".[dev]"
```

Para os comandos `assistente` e `assistente-cerebro` funcionarem em qualquer terminal, adicione a pasta deles ao PATH do seu usuário:

```powershell
[Environment]::SetEnvironmentVariable("Path", [Environment]::GetEnvironmentVariable("Path", "User") + ";$env:LOCALAPPDATA\Assistente\venv\Scripts", "User")
```

Feche e abra o terminal para a mudança valer. Não é preciso "ativar" o ambiente com `Activate.ps1`, que o Windows costuma bloquear.

### 4. Créditos da API (plano Max)

O plano Max inclui US$ 100 por mês em créditos de API. Eles vencem no fim de cada ciclo e não acumulam.

1. O plano precisa ter pelo menos 7 dias.
2. No navegador, abra claude.ai e vá em **Configurações > Cobrança**.
3. Em **Créditos de API**, escolha a organização do Claude Console que vai receber os créditos. **Ela não pode ser trocada depois**, só pelo suporte.
4. Os créditos aparecem em platform.claude.com, na página de cobrança, em **Créditos promocionais**.

Quando os créditos acabam, o assistente para até o mês seguinte. Nada é cobrado no plano.

### 5. Limite de gasto no Console

Em platform.claude.com, defina um **limite de gasto** para a organização. É uma segunda proteção, além do limite de US$ 90 por mês que o próprio assistente respeita.

### 6. A chave da API

Crie uma chave no Claude Console, na área de chaves de API. Depois, guarde a chave no Gerenciador de Credenciais do Windows:

```powershell
keyring set assistente anthropic
```

Cole a chave quando ele pedir. Ela não aparece na tela, e isso é normal. **Nunca** coloque a chave num arquivo do projeto: esta pasta vai para o OneDrive e para o GitHub.

## Como usar

Abra dois terminais.

No primeiro, ligue o cérebro e deixe aberto:

```powershell
assistente-cerebro
```

No segundo, converse:

```powershell
assistente
```

Escreva normalmente. Comandos:

| Comando | O que faz |
| --- | --- |
| `/foto [pergunta]` | Tira uma foto da webcam e pergunta sobre ela |
| `/projetos` | Lista os projetos |
| `/memorias [busca]` | Mostra o que ele lembra |
| `/gasto` | Gasto do mês |
| `/ajuda` | Mostra os comandos |
| `/sair` | Encerra a conversa e organiza a memória |

Algumas coisas sempre pedem a sua confirmação (`Confirma? (s/n)`): criar, arquivar ou apagar um projeto e esquecer memórias. A foto também: ele pergunta `Posso tirar uma foto? (s/n)` antes.

### Exemplos

- "me dá uma ideia de jantar rápido com frango"
- "lembra que eu prefiro voos de manhã"
- "quanto está o dólar hoje?"
- `/foto o que está escrito nesse rótulo?`
- "cria um projeto chamado Mudança para organizar a troca de apartamento"
- "vamos continuar o projeto da mudança"
- "esquece o que eu falei sobre o voo"

As regras de segurança de eletrônica (energia desligada, multímetro, 5 a 12 V) só entram quando você estiver montando ou conferindo um circuito.

### Se algo der errado

| Mensagem | O que fazer |
| --- | --- |
| "O cérebro não está rodando" | Abra outro terminal e rode `assistente-cerebro` |
| "Não achei a chave da API" | Rode `keyring set assistente anthropic` |
| "O Ollama não respondeu" | Abra o Ollama pelo menu Iniciar. Enquanto isso, ele busca só por palavra |
| "O limite de gasto do mês foi atingido" | Espere o mês virar ou aumente `ASSISTENTE_MONTHLY_LIMIT_USD` |
| "Não consegui tirar a foto" | Confira se a webcam está ligada e se outro programa não está usando |

### Configurações

Todas são opcionais e funcionam como variáveis de ambiente:

| Variável | Padrão | Para quê |
| --- | --- | --- |
| `ASSISTENTE_DATA_DIR` | `%LOCALAPPDATA%\Assistente` | Onde ficam banco, fotos e token |
| `ASSISTENTE_ASSISTANT_NAME` | `Assistente` | Nome dele |
| `ASSISTENTE_MONTHLY_LIMIT_USD` | `90` | Limite de gasto por mês, em dólares |
| `ASSISTENTE_MIN_SIMILARITY` | `0.35` | Nota mínima para uma lembrança entrar na conversa |
| `ASSISTENTE_PORT` | `8765` | Porta do cérebro |
| `ASSISTENTE_URL`, `ASSISTENTE_TOKEN` | local | Para o terminal falar com um cérebro em outro computador |

## Prova da memória

Uma prova com 60 fatos inventados e 30 perguntas confere se a memória funciona. Ela usa um banco temporário, o Ollama e o Claude de verdade, e custa menos de US$ 0,10.

```powershell
& "$env:LOCALAPPDATA\Assistente\venv\Scripts\python.exe" -m evals.run
```

Para testar várias notas mínimas sem usar o Claude:

```powershell
& "$env:LOCALAPPDATA\Assistente\venv\Scripts\python.exe" -m evals.run --sweep
```

### Resultado em 14/12/2026 (nota mínima 0,35)

| Medida | Resultado | Meta |
| --- | --- | --- |
| Lembrar (memória certa entre as 5 primeiras) | 20/20 | 18 |
| Não inventar (diz que não lembra) | 5/5 | 4 |
| Atualizar (usa a informação nova) | 5/5 | 5 |
| Tempo da busca (p95) | 55 ms | 200 ms |

Na varredura, as notas 0,30 e 0,40 acertaram 19 e 18 de 20, e a 0,50 só 14. Por isso o padrão passou de 0,50 para 0,35.

## Teste manual

### Memória entre conversas

1. Crie um projeto e conte três coisas sobre ele.
2. Rode `/sair`.
3. Abra `assistente` de novo e peça para continuar o projeto.
4. Confira se o resumo cita as três coisas.

Resultado em 14/12/2026: ele lembrou do objetivo contado na conversa anterior. O teste também mostrou que o Claude não ficava sabendo da sua resposta ao `Confirma? (s/n)`, o que já foi corrigido. Três pontos ficaram como o plano define:

- criar um projeto não abre o projeto na conversa, então o que você conta logo depois vai para Geral;
- ninguém preenche "onde parou" e "próximo passo" sozinho no fim da conversa;
- as respostas ainda saem longas e com formatação.

### Webcam

Para testar agora, use `/foto` com qualquer objeto ou texto e confira se ele descreve certo.

### Fotos da protoboard (para quando tiver os componentes)

Tire 5 fotos de montagens na protoboard, com a energia desligada, e anote se ele acertou o que viu.

| Foto | O que estava montado | O que ele disse | Acertou? |
| --- | --- | --- | --- |
| 1 | | | |
| 2 | | | |
| 3 | | | |
| 4 | | | |
| 5 | | | |

## Para quem programa

- `brain/` é o cérebro (FastAPI, SQLite com FTS5 e sqlite-vec, Ollama, Claude) e roda em Windows e Linux.
- `cli/` é o terminal e a webcam.
- `evals/` é a prova da memória.
- Testes: `python -m pytest`. Eles não usam internet, Ollama nem webcam.
- O plano da etapa 1 está em `docs/superpowers/plans/2026-12-08-cerebro-etapa-1.md`. Os projetos aprovados estão em `docs/projeto/`.
