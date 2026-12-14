# Handoff: trilha STT (whisper.cpp + Vulkan)

## O que foi instalado e onde

| O quê | Onde | Tamanho |
| --- | --- | --- |
| `whisper-server.exe` (v1.9.6, Vulkan, estático, sem DLLs) | `%LOCALAPPDATA%\Assistente\bin\whisper\` | 44,4 MB |
| `whisper-cli.exe` (mesma compilação) | `%LOCALAPPDATA%\Assistente\bin\whisper\` | 44,2 MB |
| `jfk.wav` (amostra do whisper.cpp, usada pelo benchmark) | `%LOCALAPPDATA%\Assistente\bin\whisper\` | 0,35 MB |
| Modelo `ggml-large-v3-turbo.bin` (SHA-256 conferido) | `%LOCALAPPDATA%\Assistente\models\whisper\` | 1.624.555.275 bytes |
| SDK do Vulkan 1.4.363.0 (winget `KhronosGroup.VulkanSDK`, `copy_only=1`) | `D:\VulkanSDK\1.4.363.0` | só para compilar |
| Código e compilação do whisper.cpp v1.9.6 | `D:\AssistenteBuild\whisper.cpp` (+ `D:\AssistenteBuild\build-whisper.cmd`) | só para compilar |

O winget também conferiu a dependência `Microsoft.VCRedist.2015+.x64` do SDK. O instalador do SDK
pediu permissão de administrador (o winget avisou "Expect a prompt") e terminou com sucesso.

**Para liberar espaço** (nada disso é usado em tempo de execução, porque os executáveis são estáticos):

```powershell
Remove-Item -Recurse -Force D:\AssistenteBuild
D:\VulkanSDK\1.4.363.0\maintenancetool.exe purge   # ou: winget uninstall --id KhronosGroup.VulkanSDK
```

Para recompilar depois disso, basta rodar `scripts\build-whisper.ps1` de novo (ele reinstala o SDK e
baixa o código).

## Comandos para reproduzir

```powershell
powershell -ExecutionPolicy Bypass -File scripts\get-whisper-model.ps1   # baixa e confere o modelo
powershell -ExecutionPolicy Bypass -File scripts\build-whisper.ps1       # SDK + clone + compilação + cópia
```

Os dois podem ser rodados de novo: o modelo correto não é baixado outra vez, e a compilação é incremental.
`build-whisper.ps1 -Clean` apaga a compilação anterior.

O script de compilação chama, dentro de um `.cmd` gerado (`VsDevCmd.bat -arch=amd64` mais o CMake e o
Ninja que vêm com as Build Tools, porque o `VsDevCmd` não os põe no PATH nesta máquina):

```
cmake -S D:\AssistenteBuild\whisper.cpp -B D:\AssistenteBuild\whisper.cpp\build-vulkan -G Ninja
      -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_VULKAN=ON -DWHISPER_BUILD_SERVER=ON
      -DWHISPER_BUILD_EXAMPLES=ON -DWHISPER_BUILD_TESTS=OFF -DGGML_NATIVE=ON
cmake --build ...\build-vulkan --config Release --target whisper-server whisper-cli
```

`GGML_NATIVE=ON` otimiza para este processador. Se o executável for copiado para outro PC, recompile lá.

## Prova de que roda na GPU

Trecho do log ao carregar o modelo (14/12/2026):

```
whisper_init_with_params_no_state: use gpu    = 1
ggml_vulkan: Found 1 Vulkan devices:
ggml_vulkan: 0 = AMD Radeon RX 9070 XT (AMD proprietary driver) | uma: 0 | rebar: 0 | fp16: 1 | bf16: 1 | fp4: 0 | warp size: 64 | shared memory: 32768 | int dot: 1 | matrix cores: KHR_coopmat
whisper_model_load:      Vulkan0 total size =  1623.92 MB
whisper_backend_init_gpu: using Vulkan0 backend
```

Primeira medida: `jfk.wav` (11 s, inglês) transcrito em 0,61 s, com o texto certo. O servidor ficou
pronto (modelo carregado + aquecimento) em 12,8 s.

## Opções do whisper-server

Conferidas no `whisper-server.exe --help` de verdade: `-m` (modelo), `--host`, `--port`, `-l` (idioma),
`-t` (threads), `-ng` (sem GPU), `-nt` (sem marcas de tempo), `-fa`/`-nfa` (flash attention, ligada por
padrão), `-sns` (suprimir tokens de não-fala), `-dev` (qual GPU). `GET /health` responde 503 enquanto o
modelo carrega e 200 quando está pronto. `POST /inference` aceita multipart com `file`, `language`,
`temperature`, `response_format`, `prompt` e outros.

## Benchmark (`python -m voice.bench_stt`, 14/12/2026)

Cada linha: o mesmo áudio transcrito 5 vezes pelo `whisper-server` (modelo `ggml-large-v3-turbo`,
idioma `pt`, `temperature=0`). O áudio padrão é gerado com a voz "Microsoft Maria Desktop" (pt-BR) do
Windows em `%LOCALAPPDATA%\Assistente\tmp\bench-pt.wav`.

| Modo | Áudio | Ligar (carga + aquecimento) | Mediana | Pior | Fator de tempo real |
| --- | --- | --- | --- | --- | --- |
| GPU (Vulkan, RX 9070 XT) | frase padrão, 9,8 s | 4,33 s | 0,25 s | 0,25 s | 0,025 |
| GPU (Vulkan, RX 9070 XT) | frase curta, 5,8 s | 3,86 s | 0,23 s | 0,23 s | 0,039 |
| CPU (`--cpu`, 4 threads, padrão do servidor) | frase padrão, 9,8 s | 23,67 s | 20,09 s | 21,25 s | 2,060 |

**Meta cumprida:** 5,8 s de fala em 0,23 s na GPU (a meta era até 1,5 s para 5 s). O texto saiu certo nos
dois modos:

- 9,8 s: "Oi, assistente. Qual é a previsão do tempo para amanhã em São Paulo e o que eu tenho marcado na agenda?"
- 5,8 s: "Abre o projeto da reforma da casa e me diz o que falta fazer."

A CPU é cerca de 80 vezes mais lenta e não serve para conversa: o modo `-ng` só vale como diagnóstico.
A primeira carga do modelo depois da compilação levou 12,8 s (compilação dos shaders do Vulkan); as
seguintes, cerca de 4 s.

Comandos:

```powershell
python -m voice.bench_stt                 # GPU, frase padrão
python -m voice.bench_stt --cpu           # CPU
python -m voice.bench_stt --wav ARQUIVO   # outro áudio (convertido com o ffmpeg se não for WAV 16 kHz mono)
python -m voice.whisper_server            # liga o servidor na porta 8767 e espera Ctrl+C
```

O benchmark escreve só em `%LOCALAPPDATA%\Assistente\tmp` (o WAV gerado) e em `logs\whisper.log`;
não toca no banco de dados.

## O que a integração precisa saber

- `WhisperServer.start()` espera `GET /health` responder 200 (o servidor responde 503 enquanto carrega o
  modelo) e, com `warm_up=True`, transcreve 1 s de silêncio uma vez. Erros viram `WhisperServerError`
  com mensagem em português (executável ou modelo faltando, porta ocupada, processo que fechou com as
  últimas linhas do log, tempo esgotado). `stop()` mata a árvore de processos com `taskkill /T /F` no
  Windows (o `python.exe` do venv é um lançador com um processo filho) e pode ser chamado mais de uma vez.
- Comando usado: `whisper-server.exe -m <modelo> --host 127.0.0.1 --port 8767 -l pt -nt` (mais `-t N`
  e `-ng` quando pedidos). A flash attention já vem ligada por padrão nesta versão.
- `WhisperServerSTT` devolve **exatamente um** `TranscriptionFrame` por trecho, inclusive quando o trecho
  não tem áudio nenhum (por exemplo, se o `PushToTalkGate` mandar início e fim sem áudio entre eles, ou o
  serviço estiver mudo): nesse caso a classe empurra um `TranscriptionFrame("")` na hora. Em erro HTTP,
  um `ErrorFrame` (não fatal, sem `exception`, para o Pipecat não marcar o serviço como inutilizável) sobe
  antes da transcrição vazia.
- Trechos em silêncio (RMS da janela de 30 ms mais alta abaixo de 200) não vão para o servidor. O trecho
  inclui até 1 s de áudio antes do início e 0,5 s de silêncio no fim (comportamento do Pipecat).
- `clean_transcript` tira marcas entre colchetes, parênteses, asteriscos e notas musicais, e as frases
  inventadas no silêncio (créditos de legenda, "Amara.org", "Obrigado por assistir", "Inscreva-se no
  canal", "Deixe seu like", "Ative o sininho", "Até o próximo vídeo"), frase por frase. Decisão: um
  "Obrigado." sozinho é **mantido**, porque o usuário pode estar agradecendo de verdade e o silêncio puro
  já é barrado antes de chegar ao Whisper.
- A sessão `aiohttp` é única por serviço e fechada em `stop`/`cancel`/`cleanup`.

## Problemas e desvios

- O `VsDevCmd.bat` desta máquina não põe o CMake e o Ninja das Build Tools no PATH (avisa que não acha o
  `vswhere.exe`). O script acrescenta os caminhos deles à mão.
- O Windows PowerShell 5.1 lê scripts sem BOM como ANSI; os dois `.ps1` estão em UTF-8 **com BOM** para os
  acentos das mensagens saírem certos. Mantenha assim ao editar.
- O espaço livre no C: caiu de cerca de 7 GB para cerca de 5,1 GB depois do modelo (1,6 GB) e dos
  executáveis (0,09 GB). Todo o resto ficou no D:.
- Nenhum pacote do pip foi instalado.
