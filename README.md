# Assistente pessoal

Um assistente pessoal para qualquer assunto: conversa com você por voz numa janela com uma esfera animada, ou pelo terminal. Ele lembra das conversas, pesquisa na internet e olha pela webcam. Projetos são opcionais e servem para separar assuntos longos. Estamos na etapa 4: o cérebro (etapa 1) ganhou voz e tela (etapa 2), atende pelo nome **Thyx** sem você tocar em nada (etapa 3) e cuida de lembretes e rotinas com hora marcada (etapa 4).

Ele tem quatro partes, todas rodando no seu PC:

- **O cérebro** (`assistente-cerebro`) guarda a memória e fala com o Claude.
- **O servidor de voz** (`assistente-voz`) recebe o som do microfone, transforma em texto com o Whisper, manda o texto para o cérebro e fala a resposta com a voz do Piper.
- **A tela** (Electron) mostra a esfera, a legenda e o painel lateral.
- **O terminal** (`assistente`) continua funcionando como antes, para conversar escrevendo.

O comando `assistente-tela` liga tudo de uma vez. O som da sua voz nunca sai do PC: para a internet vai só o texto do que você pediu depois de dizer o nome (ou segurando a barra de espaço).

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

### 7. Voz e tela (etapa 2)

Neste PC falta só o passo 1 (os passos 2 a 5 já foram feitos em 14/12/2026). Os outros ficam aqui para reinstalar ou montar em outro computador. Rode de dentro da pasta do projeto, nesta ordem:

```powershell
# 1. Registra os comandos novos (assistente-tela, assistente-voz, assistente-backup)
#    e instala as peças de voz (Pipecat e Piper) nas versões testadas.
#    Antes, feche o assistente-cerebro e o assistente, senão o Windows não deixa trocar os arquivos.
& "$env:LOCALAPPDATA\Assistente\venv\Scripts\python.exe" -m pip install -e ".[dev,voice]"

# 2. Modelo do Whisper (1,6 GB): baixa e confere a "impressão digital" do arquivo
powershell -ExecutionPolicy Bypass -File scripts\get-whisper-model.ps1

# 3. Whisper com a placa de vídeo (Vulkan): instala o kit do Vulkan e compila (pede permissão de administrador uma vez)
powershell -ExecutionPolicy Bypass -File scripts\build-whisper.ps1

# 4. Voz em português (63 MB)
& "$env:LOCALAPPDATA\Assistente\venv\Scripts\python.exe" -m voice.tts

# 5. A janela (Electron, 371 MB)
powershell -ExecutionPolicy Bypass -File scripts\install-screen.ps1
```

Todos podem ser rodados de novo: o que já está pronto não é baixado outra vez.

O que fica instalado e onde:

| O quê | Onde | Tamanho |
| --- | --- | --- |
| `whisper-server.exe` e `whisper-cli.exe` (whisper.cpp v1.9.6 com Vulkan) | `%LOCALAPPDATA%\Assistente\bin\whisper\` | 89 MB |
| Modelo `ggml-large-v3-turbo.bin` | `%LOCALAPPDATA%\Assistente\models\whisper\` | 1,6 GB |
| Voz `pt_BR-faber-medium` | `%LOCALAPPDATA%\Assistente\models\piper\` | 63 MB |
| Electron 45.7.0 | `%LOCALAPPDATA%\Assistente\electron\` | 371 MB |
| Kit do Vulkan e código do whisper.cpp (só para compilar) | `D:\VulkanSDK` e `D:\AssistenteBuild` | pode apagar |
| Registros (logs) | `%LOCALAPPDATA%\Assistente\logs\` | pequenos |

Para liberar espaço no D: (o assistente não usa esses arquivos para rodar): `Remove-Item -Recurse -Force D:\AssistenteBuild` e `D:\VulkanSDK\1.4.363.0\maintenancetool.exe purge`. Para compilar de novo depois, basta rodar o `build-whisper.ps1`.

O whisper foi compilado para este processador. Em outro PC (por exemplo, o servidor da etapa futura), compile de novo lá.

## Conversar por voz

**Na primeira vez neste PC**, faça antes estes dois passos:

1. Feche o `assistente-cerebro` e o `assistente` antigos, se estiverem abertos (Ctrl+C em cada terminal).
2. Abra o assistente pelo atalho que já vem na pasta do projeto, sem instalar nada:

```powershell
cd "$env:OneDrive\Documentos\Projetos\assistente"
.\assistente-tela.cmd
```

O atalho funciona sempre. Se preferir digitar só `assistente-tela` em qualquer pasta, rode uma vez o passo 1 da seção "7. Voz e tela" (o `pip install`). Depois disso, basta abrir um terminal e rodar:

```powershell
assistente-tela
```

Ele liga o cérebro (se ainda não estiver ligado), o Whisper, o servidor de voz e abre a janela. Leva uns 25 segundos. Quando a esfera aparecer, mais apagada, com "dormindo" no topo e a legenda **"Diga "Thyx" para me chamar, ou segure a barra de espaço."**, está pronto.

Se um `assistente-cerebro` antigo (de uma etapa anterior, sem rotinas) já estiver aberto, o `assistente-tela` avisa e para: feche o cérebro antigo com Ctrl+C e rode de novo.

### Como falar segurando a tecla

A barra de espaço continua valendo, e é o jeito mais garantido. Veja também "Chamar pelo nome", logo abaixo.

1. Com a janela em foco, **segure a barra de espaço** (ou clique e segure na esfera).
2. A esfera fica verde e a legenda diz "Estou ouvindo.". Fale normalmente.
3. **Solte** para mandar. A esfera fica amarela ("pensando") e a legenda mostra o que ele entendeu.
4. Ele responde falando, em 1 a 3 frases curtas. A esfera fica laranja e pulsa com a voz dele.
5. O que é longo demais para falar (listas, passos, tabelas, fontes da internet) aparece **escrito no painel lateral**.

Detalhes:

- Um toque rápido (menos de um quarto de segundo) não vale como pergunta.
- Ele espera um pouquinho depois que você solta, para não cortar o fim da frase.
- Apertar o espaço enquanto ele fala faz ele parar e ouvir você.
- Apertar enquanto ele pensa só mostra "Um instante, ainda estou pensando.".
- **Esc** fecha o painel. Sem painel aberto e com ele falando, Esc faz ele parar.
- Dizer **"pode fechar"** ou **"fecha o painel"** fecha o painel sem gastar uma pergunta.
- **F11** liga e desliga a tela cheia.
- **Mudo** desliga o microfone: nem o nome nem a tecla de espaço funcionam, e os avisos de rotina não são falados (vão para "Esperando você").
- Pedidos que mudam alguma coisa (criar, juntar ou apagar projeto, esquecer memórias, cancelar todas as rotinas) aparecem no painel com **Confirmar** e **Cancelar**. Só o clique confirma; a voz não confirma.
- Quando ele quiser ver algo, aparece "Posso tirar uma foto?". No **Sim**, a tela tira uma foto da webcam e manda para ele.
- Para fechar tudo, feche a janela. O que o `assistente-tela` ligou é desligado, e a conversa é encerrada no cérebro para a memória ser organizada. Um cérebro que já estava ligado antes continua ligado.

### Chamar pelo nome

Diga **"Thyx"** no começo da frase, sem tocar em nada:

- De uma vez: **"Thyx, que horas são?"**
- Ou em duas partes: **"Thyx"**, espere a esfera ficar verde (uns 2 segundos) e faça a pergunta. Você tem 6 segundos para começar a falar.
- Pode vir um cumprimento antes: "Oi, Thyx, ...", "Bom dia, Thyx, ...".

O nome só vale **na primeira palavra**. "Eu falei com o Thyx ontem" não acorda o assistente.

**Conversa contínua.** Depois de responder, ele continua ouvindo **sem precisar do nome** por 10 segundos: a esfera fica verde e aparece "Pode continuar falando. Diga “encerrar” para terminar.". Cada resposta abre mais 10 segundos. A conversa termina:

- depois de **10 segundos em silêncio**; ou
- quando você pede para encerrar, numa frase que só diz isso: **"encerrar"**, **"vamos encerrar por enquanto"**, **"pode terminar por hoje"**, **"tchau"**, **"valeu"**, **"obrigado"**, **"é só isso"**, **"pode parar"**. Ele não manda isso para o Claude e volta a dormir em silêncio.

Depois disso, é preciso dizer "Thyx" de novo. Durante esses 10 segundos, tudo o que for dito perto do microfone vai para o Claude, mesmo sem o nome. Mudo, a barra de espaço e desligar o nome também encerram a conversa.

O que a esfera mostra:

| No topo | Esfera | O que significa |
| --- | --- | --- |
| dormindo | menor e mais apagada, respirando devagar | Está esperando o nome. Ouve só aqui no PC |
| ouvindo o nome | mexe um pouco com a sua voz | Ouviu alguém falar e está conferindo se a frase começa com "Thyx" |
| ouvindo | verde | Reconheceu o nome e está ouvindo a pergunta |
| em repouso | normal | O nome está desligado (ou o Whisper caiu): só a barra de espaço funciona |

Uma pergunta curta ("Thyx, que horas são?") vai direto de "ouvindo o nome" para "pensando". Numa frase mais longa, a esfera fica verde ainda enquanto você fala.

**O que fica no PC e o que vai para a nuvem.** O microfone fica ligado o tempo todo, mas o som só é analisado aqui: um detector de voz (Silero, no processador) percebe quando alguém fala, e o Whisper (na placa de vídeo) escreve só o começo da fala. Se a frase não começa com o nome, ela é jogada fora: não vai para o Claude, não aparece na tela e não fica gravada em lugar nenhum, nem nos registros. Para a internet vai só o texto da pergunta que veio depois do nome. O som nunca é gravado no disco.

**Mudo** para toda a escuta: com ele ligado, o nome e a tecla não funcionam.

**Calibrar (recomendado na primeira vez).** "Thyx" é um nome curto, e o Whisper às vezes escreve "Tix", "Cheeks" ou "Chiques". A calibração ensina como ele escreve o nome na **sua** voz:

1. Clique no nome **Thyx**, no topo da janela. Abre o painel "Nome de chamada".
2. Clique em **Calibrar**.
3. Fale só **"Thyx"** cinco vezes, com uma pausa entre elas. O painel mostra o que ele entendeu em cada vez.
4. No fim aparece algo como "Antes eu reconhecia 3 de 5. Agora reconheço 5 de 5.". O que ele aprendeu fica guardado em `%LOCALAPPDATA%\Assistente\wake.json`.

Pode calibrar de novo quando quiser; as grafias aprendidas se somam.

**Desligar o nome.** No mesmo painel, clique em **Desligar** (e em **Ligar** para voltar). Fica guardado. Para desligar sempre, sem depender do painel, defina `ASSISTENTE_WAKE=off` (veja Configurações).

**Se ele acordar sozinho** (uma TV ou outra pessoa falando algo parecido com "Thyx" no começo da frase): clique em **Mudo** enquanto isso acontece, ou desligue o nome no painel. A pergunta que ele "ouviu" aparece na legenda, então dá para ver o que confundiu. Avise para ajustarmos a lista de grafias.

**Se ele não acordar:** calibre (passo acima), fale o nome um pouco mais devagar e sem emendar na palavra seguinte, ou diga só "Thyx", espere a esfera ficar verde e pergunte. A barra de espaço continua funcionando sempre.

### Botões laterais

| Botão | O que faz hoje |
| --- | --- |
| Projetos | Lista os projetos (só leitura) |
| Memórias | Mostra o que ele lembra, com busca (só leitura; para esquecer, peça por voz) |
| Câmera | Mostra a webcam ao vivo e tem o botão "Tirar foto e perguntar" |
| Mudo | Liga e desliga o microfone (e toda a escuta pelo nome) |
| Conversas | Avisa que a lista de conversas antigas chega em breve |
| Tarefas | Avisa que chega na etapa 7 |
| Rotinas | A lista "Esperando você" e as rotinas, com Pausar, Retomar e Cancelar (veja "Rotinas e lembretes") |
| Navegador | Avisa que chega na etapa 5 |
| O nome no topo (Thyx) | Abre o painel "Nome de chamada": ligar, desligar e calibrar |

### Exemplos para testar

- "Thyx, que dia é hoje?" (sem tocar em nada)
- "que dia é hoje?" (segurando a barra de espaço)
- "Thyx, me lembra de beber água daqui a dois minutos."
- "qual é a capital do Paraná?"
- "me passa os passos para fazer café coado" (abre o painel com a lista)
- "compara três fontes de 5 V" (abre o painel com a comparação)
- "pesquisa na internet a cotação do dólar hoje" (pesquisa e mostra as fontes no painel)
- "pode fechar"

### Se algo der errado com a voz ou a tela

| O que aparece | O que fazer |
| --- | --- |
| `assistente-tela` diz "Antes de abrir, falta instalar" | Rode o comando que ele mostra ao lado de cada item |
| Depois de um Ctrl+C aparece "Deseja finalizar o arquivo em lotes (S/N)?" | Digite `S` e Enter. Tudo já foi desligado. O jeito normal de sair é fechar a janela |
| "O cérebro que já está ligado é de uma versão antiga" | Feche o `assistente-cerebro` aberto (Ctrl+C) e rode `assistente-tela` de novo |
| A esfera fica em "em repouso" e o nome não funciona | O nome está desligado (clique no nome no topo e em Ligar), o Mudo está ligado, ou o Whisper não respondeu: nesse caso aparece "O Whisper não respondeu. O nome fica desligado por um minuto; use a barra de espaço." e ele tenta de novo sozinho |
| Ele não acorda quando digo "Thyx" | Calibre o nome (seção "Chamar pelo nome"), fale o nome um pouco mais devagar, ou diga só "Thyx" e espere a esfera ficar verde |
| Ele acorda sem eu chamar | Ligue o Mudo ou desligue o nome no painel "Nome de chamada". Veja na legenda o que ele entendeu e avise |
| Um lembrete não foi falado | Veja em Rotinas > "Esperando você". Ele não fala com Mudo, com a janela fechada ou no horário de silêncio |
| "As rotinas com inteligência chegaram ao limite de gasto de hoje" (ou "pararam: o limite de gasto do mês...") | O limite diário (US$ 1) ou o do mês foi atingido. Os lembretes continuam; tarefas e vigias voltam no dia seguinte |
| Uma rotina aparece como pausada | Ela falhou três vezes seguidas. Veja o motivo no painel Rotinas e clique em Retomar |
| O Windows pergunta sobre o Firewall para o `python.exe` | Na primeira vez pode acontecer. Permita **só em redes privadas**: tudo fica no próprio PC (127.0.0.1) |
| A legenda fica em "Conectando ao assistente..." | O servidor de voz não está no ar. Veja `%LOCALAPPDATA%\Assistente\logs\voice.log` |
| "Não consegui abrir o microfone" | Confira se o headset está conectado e escolhido como microfone padrão do Windows |
| "Não entendi. Pode repetir?" | Ele não ouviu fala. Segure a tecla um pouco antes de começar e solte só depois de terminar |
| "Não consegui falar com o cérebro do assistente" | O cérebro caiu. Veja `logs\brain.log`, feche a janela e abra de novo |
| "O limite de gasto do mês foi atingido." | Aparece escrito, sem voz. Espere o mês virar ou aumente `ASSISTENTE_MONTHLY_LIMIT_USD` |
| "O whisper-server não ligou" | Veja `logs\whisper.log`. Se o arquivo não existir, rode `scripts\build-whisper.ps1` |
| "A janela não abriu (ela já está aberta?)" | Só pode haver uma janela. Procure a que já está aberta |
| Fechei o terminal do `assistente-tela` (e não a janela) | Isso desliga o cérebro, o Whisper e a voz. A janela percebe e fecha sozinha em até 2 segundos. O jeito certo de encerrar é fechar a janela |
| A voz lê uma sigla ou nome em inglês de um jeito estranho | É limitação da voz do Piper (por exemplo, "SG90" vira "ésse gê noventa") |

Registros de cada parte: `%LOCALAPPDATA%\Assistente\logs\` (`brain.log`, `whisper.log`, `voice.log`, `screen.log` e `electron.log`).

### Conferências sem falar no microfone

```powershell
$py = "$env:LOCALAPPDATA\Assistente\venv\Scripts\python.exe"
& $py -m voice.bench_stt            # mede o Whisper na placa de vídeo
& $py -m voice.tts "Olá, tudo bem?" # grava uma frase em %LOCALAPPDATA%\Assistente\tmp
& $py -m voice.selfcheck            # conversa completa com um cérebro de teste (não gasta nada)
& $py -m voice.wake_check --port 18767  # confere o nome com vozes do Piper e o Whisper de verdade (não gasta nada; leva uns 3 minutos)
assistente-tela --mock              # só a janela, com uma conversa simulada
```

Se os comandos ainda não estiverem instalados, use `.\assistente-tela.cmd` de dentro da pasta do projeto, com as mesmas opções (`.\assistente-tela.cmd --mock`, `.\assistente-tela.cmd --sem-janela`).

Para conferir com o Claude de verdade (gasta uma pergunta, uns US$ 0,02): abra `assistente-tela --sem-janela` num terminal e, em outro, rode `& $py -m voice.selfcheck --real-brain`.

Com o `assistente-tela --sem-janela` aberto, também dá para conferir:

- `& $py -m voice.selfcheck --wake`: toca "Thyx, que horas são?" **sem a tecla** e espera a resposta falada (gasta uma pergunta).
- `& $py -m voice.selfcheck --reminder`: grava um lembrete para daqui a 1 minuto e espera ele ser falado (não gasta nada; o lembrete de teste fica no histórico das rotinas).
- `& $py -m voice.selfcheck --sem-nome`: toca 30 segundos de frases sem o nome; ele não pode acordar (não gasta nada).

### Números medidos neste PC (14/12/2026)

| Medida | Resultado | Meta |
| --- | --- | --- |
| Whisper na RX 9070 XT, frase de 5,8 s | 0,23 s | até 1,5 s |
| Whisper na RX 9070 XT, frase de 9,8 s | 0,25 a 0,27 s | |
| Whisper só no processador, frase de 9,8 s | 20 s (não serve para conversa) | |
| Piper: primeiro som de uma frase de 12 palavras | 0,25 s | até 0,7 s |
| De soltar a tecla ao primeiro som, com o Claude de verdade ("Qual é a capital do Paraná?") | 4,1 s | até 6 s |
| O mesmo, com a janela de verdade ("Quais são os três maiores planetas...") | 4,0 s | até 6 s |
| De soltar a tecla ao primeiro som, pergunta simples (revisão) | 1,95 s | até 6 s |
| De soltar a tecla ao primeiro som, resposta com painel | 7,1 e 7,7 s (**passa da meta**) | até 6 s |
| De soltar a tecla ao primeiro som, resposta com pesquisa na internet | 8,9 s (**passa da meta**) | até 6 s |
| Duração da parte falada, resposta com painel (3 frases) | até 18 s | |
| De soltar a tecla ao primeiro som, com o cérebro de teste | 0,95 s | |
| Ligar tudo com `assistente-tela` | cerca de 25 s | |
| Nome sozinho ("Thyx."), voz do Piper, sem calibrar | 11 ou 12 de 12 (varia de uma rodada para outra) | |
| Nome com pergunta ("Thyx, que horas são?") | 22 a 24 de 24 | 90% ou mais |
| Cumprimento com nome ("Bom dia, Thyx. ...") | 9 a 12 de 12 (varia de uma rodada para outra) | |
| Falsos alarmes: 72 frases sem o nome ou com palavras parecidas ("Fix", "Tia", "Pix", "tique-taque", "o Thyx" no meio) e 4 ruídos | 0 | 0 |
| Frases que começam com palavra de verdade aceita como grafia do nome ("Chiques demais...", "Tiques nervosos...") | acorda em 9 a 12 de 12 (custo conhecido, ver Limites) | |
| Cada conferência do começo da fala no Whisper | 0,19 s em média | |
| Peso da escuta contínua | servidor de voz: cerca de 13% de um núcleo com a janela aberta (10% com Mudo); Whisper: 0% em silêncio, cerca de 0,2 s de placa por fala conferida | |
| Do fim de "Thyx, que horas são?" ao primeiro som da resposta (Claude de verdade) | 3,4 s | até 6 s |
| Lembrete criado por voz para daqui a 1 minuto | falado entre 0 e 20 s depois da hora (o agendador confere a cada 15 s; a voz busca avisos a cada 5 s) | |
| Gasto de um lembrete na hora do aviso | zero (não usa o Claude) | |
| Gasto de uma tarefa com pesquisa ("resumo de uma frase sobre o tempo em Curitiba") | US$ 0,06 | |
| Gasto de uma conferência de vigia com pesquisa | US$ 0,05 | |

Os números do nome são com a voz sintética do Piper; a sua voz pode ser diferente, e a calibração existe para isso.

Quase todo o tempo até a resposta é o Claude pensando. Hoje a resposta inteira, com o painel, é gerada antes de a voz começar; por isso as respostas com painel ou pesquisa passam de 6 s. Melhoria planejada: receber a resposta do Claude aos poucos (streaming) e mandar a primeira frase para a voz assim que ela ficar pronta, e pedir frases faladas mais curtas.

### Limites destas etapas

- "Thyx" é um nome de uma sílaba. Foi medido só com a voz do Piper; com a sua voz, calibre e faça o teste manual. Se ele errar mais de uma vez em cinco mesmo calibrado, as saídas são um apelido mais longo ("Thyx aí") ou a barra de espaço.
- Depois de cada resposta é preciso dizer o nome de novo (não há conversa contínua).
- Fale a pergunta de uma vez: uma pausa de quase um segundo no meio encerra a pergunta, e só a parte de antes vai para o Claude. Para frases com pausas, use a barra de espaço.
- Não dá para interromper falando por cima: enquanto ele pensa ou fala, a escuta fica parada (para ele não ouvir a própria voz). Use a tecla ou o Esc.
- Algumas grafias aceitas do nome são palavras de verdade ("chiques", "tiques", "ticks", "tics", "cheeks", "chicks"), porque é assim que o Whisper às vezes escreve "Thyx". Uma frase que **começa** com uma delas ("Tiques nervosos são comuns.") acorda o assistente. Depois de calibrar, o arquivo `wake.json` mostra como o Whisper escreve o nome na sua voz; as grafias que você não usa podem ser tiradas da lista (é uma mudança no código, peça ao Claude).
- Ele não reconhece **quem** está falando: qualquer pessoa que diga "Thyx" no começo da frase é atendida.
- Rotinas só rodam com o cérebro ligado (o servidor com aviso no celular é uma etapa futura).
- Vigias só pesquisam na internet; conferir o preço de uma página específica chega com o navegador (etapa 5).
- As horas das rotinas seguem o relógio do Windows: mudar o fuso desloca as rotinas junto.
- Conversas, Tarefas e Navegador são botões que só avisam a etapa em que chegam.
- Se o Whisper não puder usar a placa de vídeo, ele fica cerca de 80 vezes mais lento.

## Rotinas e lembretes

Peça por voz (ou pelo terminal) e ele cria na hora, sem pedir confirmação:

| Tipo | Exemplo | O que acontece na hora marcada |
| --- | --- | --- |
| **Lembrete** | "Thyx, me lembra de treinar às 19:30." / "me lembra de beber água daqui a 10 minutos" / "toda segunda, quarta e sexta às 7 me lembra da academia" | Ele fala a frase guardada ("Lembrete: hora de treinar."). **Não usa o Claude**: funciona mesmo sem internet, sem créditos ou com o limite do mês estourado |
| **Tarefa** | "Thyx, todo dia às 8 me dá um resumo das notícias de tecnologia." | Ele pergunta ao Claude na hora (com pesquisa na internet, se precisar), fala um resumo curto e põe os detalhes no painel |
| **Vigia** | "Thyx, confere a cada 2 horas se saiu a nova versão do Godot e me avisa." | Ele confere com o Claude de tempos em tempos e **só avisa se algo mudou**. Por enquanto usa só a pesquisa na internet (não abre páginas) |

Para ver, pausar ou cancelar: botão **Rotinas** na janela, ou peça por voz ("quais são minhas rotinas?", "cancela o lembrete 3"). "Cancela todas as rotinas" pede confirmação com clique.

**Quando ele fala o aviso.** Com a janela aberta, sem Mudo e fora do horário de silêncio, ele fala o aviso e mostra um cartão acima da legenda. Ele nunca interrompe: se você estiver perguntando algo ou ele estiver respondendo, o aviso espera terminar.

**Esperando você.** O que não pôde ser falado (janela fechada, Mudo ligado, horário de silêncio, PC desligado) vai para a lista **"Esperando você"**, no painel Rotinas. O botão Rotinas mostra quantos avisos estão esperando. Clique em **Visto** em cada um, ou em **Marcar tudo como visto**. Ao abrir a janela, se houver avisos esperando, ele diz "Você tem N avisos esperando. Estão em Rotinas." (fora do horário de silêncio).

**Horário de silêncio.** Das 22:00 às 07:00 ele não fala avisos: eles vão direto para "Esperando você". Para mudar, peça: "Thyx, muda o horário de silêncio para 23:00 até 6:30" ou "desliga o horário de silêncio". Também dá para definir `ASSISTENTE_QUIET_HOURS` (o que você pedir por voz vale mais).

**Limite diário.** Tarefas e vigias gastam no máximo **US$ 1 por dia** (conta só o que as rotinas gastam, pelo dia do seu relógio). No limite, elas param até o dia seguinte e aparece um aviso; os lembretes continuam funcionando. O limite do mês (US$ 90) também vale para elas. Uma vigia a cada 30 minutos chega ao limite de US$ 1 em umas 10 horas; prefira intervalos de 2 horas ou mais.

**Se uma rotina falhar três vezes seguidas** (internet fora, por exemplo), ela é pausada e aparece um aviso. Para voltar, clique em **Retomar** no painel Rotinas. Depois de uma falha, ele tenta de novo em 10 minutos.

**PC desligado ou dormindo.** As rotinas só rodam com o cérebro ligado. Quando você ligar de novo:
- um lembrete que passou da hora há mais de 5 minutos aparece em "Esperando você" como "Lembrete perdido das 19:30: ...", sem ser falado;
- um lembrete diário que perdeu vários dias avisa uma vez só e segue para a próxima data;
- uma tarefa atrasada menos de 6 horas roda ao ligar; mais que isso, ela pula para a próxima vez.

**O que ele nunca faz sozinho.** Rotinas não fazem login, não mandam mensagens, não publicam nada e não compram nada. As tarefas só leem a memória e pesquisam na internet.

Limites: no máximo 50 rotinas ativas; uma vigia confere no máximo a cada 30 minutos; uma tarefa repetida, no máximo a cada 60 minutos.

## Manutenção da memória

O cérebro cuida da memória sozinho enquanto está ligado. Ele confere a cada hora o que está na hora de fazer.

- **Limpeza semanal:** junta lembranças repetidas (as iguais sem chamar o Claude; as parecidas com uma chamada pequena, em que o Claude só escolhe qual fica). As juntadas continuam no histórico. Só roda depois de 5 minutos sem mensagens.
- **Seu perfil:** o resumo "Sobre o usuário", que vai no começo de toda conversa, tem três partes: **Interesses**, **Jeito de pensar** (como você decide, o que valoriza, como gosta de aprender) e **Preferências**. Ao fim de cada conversa, o Organizador guarda o que ela mostrou sobre isso, e o perfil é reescrito na hora (uns US$ 0,005), não só na limpeza semanal. Pergunte "o que você sabe sobre mim?" para ver; "esquece isso" apaga o fato e o perfil se refaz sem ele.
- **Juntar projetos:** peça "junta o projeto X com o Y". Ele mostra o que muda e só faz depois do seu Confirmar.
- **Cópia de segurança diária**, criptografada, em `%OneDrive%\Assistente\backups\assistente-AAAA-MM-DD.db.enc`. Ficam as dos últimos 30 dias. As **fotos não entram** na cópia, só o banco.

### A chave da cópia

Na primeira cópia, o cérebro cria uma chave e guarda no Gerenciador de Credenciais do Windows (serviço `assistente`, usuário `backup-key`). **Sem essa chave, ninguém abre as cópias, nem você.** Se o PC quebrar, a chave vai junto. Por isso, guarde uma cópia dela fora do PC (num gerenciador de senhas ou num papel guardado):

```powershell
assistente-backup --export-key
```

Se o comando `assistente-backup` ainda não existir (falta o passo 1 da seção 7), rode o mesmo de dentro da pasta do projeto:

```powershell
& "$env:LOCALAPPDATA\Assistente\venv\Scripts\python.exe" -m brain.backup --export-key
```

Ele pergunta se você quer mesmo ver a chave e mostra na tela. Não salve a chave num arquivo dentro do OneDrive.

### Outros comandos da cópia

```powershell
assistente-backup --now                      # faz a cópia de hoje agora
assistente-backup --list                     # lista as cópias
assistente-backup --restore ARQUIVO          # abre uma cópia em %LOCALAPPDATA%\Assistente\restore
assistente-backup --restore ARQUIVO --to C:\pasta
```

A restauração nunca apaga o banco atual: ela grava o banco restaurado numa pasta nova e explica como trocar, com o cérebro fechado.

Na primeira vez que o cérebro novo for ligado, ele atualiza o banco (versão 3), cria a chave, grava a primeira cópia no OneDrive e faz a primeira limpeza (com uma ou duas chamadas pequenas ao Claude).

## Conversar pelo terminal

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
| `ASSISTENTE_ASSISTANT_NAME` | `Thyx` | Nome dele: mostrado, falado e usado para chamar |
| `ASSISTENTE_WAKE` | ligado (o que estiver no painel) | `off` desliga a chamada pelo nome, não importa o painel |
| `ASSISTENTE_WAKE_VARIANTS` | vazio | Grafias extras do nome, separadas por vírgula (por exemplo `tiquis,tikis`) |
| `ASSISTENTE_WAKE_FOLLOW_UP_SECS` | `6` | Segundos para começar a pergunta depois de dizer só o nome |
| `ASSISTENTE_WAKE_CONVERSATION_SECS` | `10` | Segundos de silêncio que encerram a conversa contínua (`0` desliga a conversa) |
| `ASSISTENTE_QUIET_HOURS` | `22:00-07:00` | Horário de silêncio dos avisos; `off` desliga. O que você pedir por voz vale mais |
| `ASSISTENTE_ROUTINES_DAILY_LIMIT_USD` | `1.0` | Limite diário de gasto das tarefas e vigias |
| `ASSISTENTE_MONTHLY_LIMIT_USD` | `90` | Limite de gasto por mês, em dólares |
| `ASSISTENTE_MIN_SIMILARITY` | `0.35` | Nota mínima para uma lembrança entrar na conversa |
| `ASSISTENTE_PORT` | `8765` | Porta do cérebro |
| `ASSISTENTE_URL`, `ASSISTENTE_TOKEN` | local | Para o terminal falar com um cérebro em outro computador |
| `ASSISTENTE_VOICE_PORT` | `8766` | Porta do servidor de voz |
| `ASSISTENTE_WHISPER_PORT` | `8767` | Porta do whisper-server |
| `ASSISTENTE_WHISPER_EXE`, `ASSISTENTE_WHISPER_MODEL` | em `bin\whisper` e `models\whisper` | Outro executável ou modelo do Whisper |
| `ASSISTENTE_PIPER_VOICE` | `pt_BR-faber-medium` | Voz do Piper |
| `ASSISTENTE_ELECTRON_EXE` | em `electron\` | Outro Electron |
| `ASSISTENTE_VOICE_URL` | `http://127.0.0.1:8766` | Endereço do servidor de voz, para a janela |
| `ASSISTENTE_BACKUP_DIR` | `%OneDrive%\Assistente\backups` | Pasta das cópias; `off` desliga a cópia |
| `ASSISTENTE_BACKUP_KEEP_DAYS` | `30` | Quantos dias de cópias guardar |
| `ASSISTENTE_BACKUP_KEY` | no Gerenciador de Credenciais | A chave da cópia em base64 (para servidor e testes) |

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

- `brain/` é o cérebro (FastAPI, SQLite com FTS5 e sqlite-vec, Ollama, Claude) e roda em Windows e Linux. Ele não importa `voice/` nem `cli/`.
- `voice/` é o servidor de voz (Pipecat 1.18): `ptt.py` (tecla de falar), `stt.py` (Whisper), `bridge.py` (cérebro e mensagens da tela), `tts.py` e `speech_text.py` (Piper), `server.py` (WebRTC e rotas), `launcher.py` (`assistente-tela`), `selfcheck.py` e `bench_stt.py` (conferências).
- `screen/` é a janela (Electron sem pacotes do npm além do próprio Electron). Não rode `npm install` nessa pasta: o Electron fica em `%LOCALAPPDATA%\Assistente\electron`.
- `cli/` é o terminal e a webcam. `evals/` é a prova da memória.
- Testes: `python -m pytest -p no:cacheprovider` e `node --test screen/test`. Eles não usam internet, Ollama, webcam, microfone, placa de vídeo nem o Claude.
- O protocolo entre a tela e o servidor de voz (rotas, mensagens do canal de dados e estados) está no plano `docs/superpowers/plans/2026-12-14-voz-e-tela-etapa-2.md`. A manutenção da memória está em `docs/superpowers/plans/2026-12-14-memoria-manutencao.md`.
- `screen/dev/echo_server.py` e `screen/dev/webrtc-check.mjs` conferem a janela com um servidor de eco, sem Whisper nem cérebro.
- O plano da etapa 1 está em `docs/superpowers/plans/2026-12-08-cerebro-etapa-1.md`. Os projetos aprovados estão em `docs/projeto/`.
