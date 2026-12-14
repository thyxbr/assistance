# Voz e tela (etapa 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O usuário abre uma janela com a esfera, segura a barra de espaço, fala, solta, e o assistente responde falando. A legenda mostra o que ele entendeu, e o painel lateral mostra por escrito o que é longo demais para falar.

**Architecture:** Três programas locais, todos em `127.0.0.1`. O cérebro da etapa 1 não muda de papel. Um servidor de voz novo (`voice/`, em Python com Pipecat) recebe o áudio da tela por WebRTC, manda o trecho falado para o `whisper-server` (whisper.cpp com Vulkan na RX 9070 XT), envia o texto para o cérebro por HTTP, e fala a resposta com o Piper. A tela (`screen/`, em Electron) desenha a esfera, envia o microfone e mostra legenda e painel. O áudio nunca sai do PC: para a nuvem vai só o texto transcrito, como na etapa 1.

```
 Tela (Electron)                Servidor de voz (Pipecat)                    Cérebro (etapa 1)
 microfone ──── WebRTC ───────► entrada ─► PushToTalkGate ─► WhisperServerSTT
 espaço ─────── canal de dados ──────────────┘                   │ HTTP                │
                                                         whisper-server :8767          │
 legenda, painel ◄── canal de dados ◄── AssistantBridge ◄────────┘                     │
                                             │  └── POST /conversations/{id}/messages ─► :8765
 alto-falante ◄──── WebRTC ◄─── saída ◄── Piper (pt_BR-faber-medium)
```

**Tech Stack:** Python 3.12, `pipecat-ai` 1.18 (`SmallWebRTCTransport`, `SegmentedSTTService`, `PiperTTSService`), `piper-tts` 1.9, whisper.cpp v1.9.6 compilado com Vulkan, modelo `ggml-large-v3-turbo`, Electron 45 (sem empacotador, sem dependências em tempo de execução), `node --test`, pytest.

**Spec:** `docs/projeto/assistente.md` ("A tela", "Como funciona" e etapa 2 da "Ordem de construção") e `docs/projeto/prototipo-tela.html`.

## Decisões do usuário (14/12/2026)

- **Ativação:** segurar a barra de espaço com a janela em foco, ou clicar e segurar a esfera. Sem nome de chamada (isso é a etapa 3).
- **Resposta por voz:** curta, de 1 a 3 frases, sem markdown. O que for longo aparece escrito no painel lateral. O terminal continua como está.
- **Instalações aprovadas:** whisper.cpp com Vulkan (do GitHub `ggml-org/whisper.cpp`), modelo `ggml-large-v3-turbo.bin` (Hugging Face `ggerganov/whisper.cpp`), voz `pt_BR-faber-medium` (Hugging Face `rhasspy/piper-voices`) e Electron pelo npm. Se faltar o SDK do Vulkan para compilar, ele vem pelo winget.

## Global Constraints

- Valem as regras do plano da etapa 1. `brain/` nunca importa `voice/`, `cli/` nem bibliotecas só de Windows. `voice/` pode importar `brain.config`.
- Portas, todas em `127.0.0.1`: cérebro `8765`, servidor de voz `8766` (`ASSISTENTE_VOICE_PORT`), whisper-server `8767` (`ASSISTENTE_WHISPER_PORT`).
- O servidor de voz exige o mesmo token do cérebro (`data_dir/token`) em toda rota, exceto `/health`. O token fica no processo principal do Electron e nunca entra na página.
- Nada grande no repositório nem no OneDrive. Em `%LOCALAPPDATA%\Assistente`: `bin\whisper\` (executáveis), `models\whisper\` e `models\piper\` (modelos), `electron\` (o Electron instalado pelo npm), `logs\`.
- Nenhum pacote novo no pip. Testes assíncronos usam `asyncio.run(...)` dentro de testes comuns (não há `pytest-asyncio`). Processadores do Pipecat são testados com `pipecat.tests.utils.run_test`.
- Testes não usam internet, GPU, microfone, alto-falante, o whisper-server de verdade nem o Claude. Conferências com hardware ou API de verdade são comandos separados (`python -m voice.bench_stt`, `python -m voice.tts`, `python -m voice.selfcheck`).
- A página do Electron não carrega nada da internet, roda com `contextIsolation`, `sandbox` e sem `nodeIntegration`, e nunca usa `innerHTML` com texto vindo do modelo, de páginas ou da memória.
- Toda mensagem na tela e no terminal em português do Brasil. Código em inglês.
- Um commit por tarefa. Sem `git push`.

**Fora desta etapa:** nome de chamada, detecção automática de fala (VAD), interromper falando por cima, navegador do assistente, rotinas, tarefas da equipe, lista de conversas antigas. Os botões desses itens existem, como no protótipo, mas abrem um painel dizendo em qual etapa chegam.

## Review Focus

1. **Toque rápido na barra de espaço:** menos de 250 ms não vira pergunta e não chama o Claude. Teste na Task I2.
2. **Silêncio ou ruído com a tecla apertada:** o Whisper costuma inventar frases como "Legendas pela comunidade". Isso é filtrado, e a tela mostra "Não entendi". Teste na Task S3.
3. **Fim da frase cortado ao soltar a tecla:** o servidor espera 350 ms depois de soltar antes de fechar o trecho. Teste na Task I2.
4. **Cérebro fora do ar ou lento:** a tela sai de "pensando" com um aviso e volta a aceitar a tecla. Teste na Task I2.
5. **Texto vindo da internet no painel:** não vira HTML nem script. Teste na Task E4.
6. **Fechar a janela:** o que o lançador abriu (cérebro, whisper-server, servidor de voz) é encerrado, e a conversa é fechada no cérebro para a memória ser organizada. Teste na Task I4.
7. **Apertar a tecla enquanto ele fala:** a fala para e ele passa a ouvir. Teste na Task I2.

## Contrato entre a tela e o servidor de voz

### Rotas HTTP do servidor de voz (`http://127.0.0.1:8766`)

| Rota | Entrada | Saída |
| --- | --- | --- |
| `GET /health` | nada | `{"ok": true, "brain": bool, "stt": bool, "tts": bool}` |
| `POST /api/offer` | `{"sdp": str, "type": "offer", "pc_id"?: str, "restart_pc"?: bool}` | `{"sdp": str, "type": "answer", "pc_id": str}` |
| `POST /api/photo` | multipart: `image` (JPEG até 10 MB), `text` | `202 {"ok": true}`; a resposta chega pelo canal de dados. `409` sem sessão aberta |

Só existe uma sessão por vez. Uma oferta nova sem `pc_id` encerra a sessão anterior.

### WebRTC

- A tela cria a conexão, adiciona **primeiro** a faixa de áudio do microfone (ela precisa ser a primeira linha de mídia da oferta) e cria um canal de dados ordenado chamado `assistente`.
- A tela espera a coleta de candidatos ICE terminar e só então envia a oferta completa. Não há envio de candidatos depois. Sem servidores STUN ou TURN.
- A faixa de áudio que volta do servidor é a voz do assistente.
- A cada segundo, a tela envia o texto `ping` pelo canal de dados (é assim que o Pipecat sabe que ela continua lá).
- Se a conexão cair, a tela tenta de novo a cada 2 segundos.

### Mensagens da tela para o servidor (JSON pelo canal de dados)

| Mensagem | Quando |
| --- | --- |
| `{"type": "ptt", "state": "down"}` | Espaço apertado, ou clique segurado na esfera |
| `{"type": "ptt", "state": "up"}` | Tecla ou clique solto, ou a janela perdeu o foco |
| `{"type": "confirm", "id": str, "accept": bool}` | Clique em Confirmar ou Cancelar de um pedido pendente |
| `{"type": "stop"}` | Esc enquanto ele fala: para a fala |

O tipo `signalling` é reservado pelo Pipecat e não é usado por nós.

### Mensagens do servidor para a tela (JSON pelo canal de dados)

| Mensagem | Significado |
| --- | --- |
| `{"type": "hello", "version": 1, "assistant": str, "project": str \| null}` | Sessão pronta |
| `{"type": "state", "state": "idle" \| "listening" \| "thinking" \| "speaking"}` | Estado atual; a tela muda a cor da esfera |
| `{"type": "transcript", "text": str}` | O que ele entendeu (legenda) |
| `{"type": "reply", "text": str, "project": str \| null, "panel": {"title": str, "markdown": str} \| null, "sources": [{"title": str, "url": str}], "pending": {"id": str, "description": str} \| null, "needs_photo": bool, "warning": str \| null}` | Resposta: `text` é o que será falado |
| `{"type": "notice", "level": "info" \| "error", "text": str}` | Aviso curto na legenda, sem voz |
| `{"type": "panel", "action": "close"}` | Fechar o painel (o usuário disse "pode fechar") |

A tela ignora tipos que não conhece. `panel.markdown` tem no máximo 20.000 caracteres e `sources` no máximo 10 itens.

### Estados

```
idle ──(tecla segurada 250 ms)──► listening ──(tecla solta + 350 ms)──► thinking
  ▲                                                                        │
  │◄──(fala terminou)── speaking ◄──(resposta do cérebro)──────────────────┘
  │◄──(nada entendido, erro, ou resposta sem texto)────────────────────────┘
speaking ──(tecla segurada 250 ms: a fala para)──► listening
thinking ──(tecla)──► aviso "Um instante, ainda estou pensando." (continua em thinking)
```

### Variáveis de ambiente lidas pelo Electron

| Variável | Padrão | Para quê |
| --- | --- | --- |
| `ASSISTENTE_VOICE_URL` | `http://127.0.0.1:8766` | Servidor de voz |
| `ASSISTENTE_URL` | `http://127.0.0.1:8765` | Cérebro (listas de projetos e memórias) |
| `ASSISTENTE_TOKEN` | conteúdo de `ASSISTENTE_DATA_DIR\token` | Token das duas APIs |
| `ASSISTENTE_DATA_DIR` | `%LOCALAPPDATA%\Assistente` | Pasta de dados |
| `ASSISTENTE_ASSISTANT_NAME` | `Assistente` | Nome mostrado |
| `ASSISTENTE_SCREEN_MOCK` | vazio | `1`: voz simulada, sem servidor |
| `ASSISTENTE_SCREEN_SELFTEST` | vazio | Caminho de um PNG: abre em modo simulado, salva uma captura e fecha |

## Contrato entre o servidor de voz e o cérebro

- `POST /conversations/{id}/messages` ganha o campo opcional `mode`: `text` (padrão, nada muda) ou `voice`.
- Em `mode=voice`, o Claude recebe uma instrução a mais: escrever primeiro o que será dito em voz alta (1 a 3 frases curtas, sem markdown, sem listas e sem links) e, se houver detalhes que valem a leitura, colocá-los depois, dentro de `<painel titulo="...">...</painel>`, em markdown.
- `ChatReply` ganha `panel: {"title": str, "markdown": str} | None`. Em `mode=voice`, `text` é só a parte falada. No histórico fica a resposta inteira.
- O servidor de voz abre uma conversa ao conectar a tela (`POST /conversations`) e a encerra ao desconectar (`POST /conversations/{id}/end`).

## Estrutura de arquivos

| Arquivo | Trilha | Responsabilidade |
| --- | --- | --- |
| `scripts/build-whisper.ps1`, `scripts/get-whisper-model.ps1` | STT | Compilar o whisper.cpp com Vulkan e baixar o modelo |
| `voice/whisper_server.py` | STT | Ligar, esperar e desligar o `whisper-server` |
| `voice/stt.py` | STT | `WhisperServerSTT`: serviço de transcrição do Pipecat |
| `voice/bench_stt.py` | STT | Medir o Whisper na RX 9070 XT |
| `voice/speech_text.py` | TTS | Limpar o texto antes de falar |
| `voice/tts.py` | TTS | Voz do Piper e serviço de fala do Pipecat |
| `screen/main.js`, `screen/preload.js` | Tela | Janela, permissões, token e chamadas HTTP |
| `screen/renderer/*` | Tela | Esfera, áudio, WebRTC, legenda e painel |
| `screen/test/*` | Tela | Testes com `node --test` |
| `scripts/install-screen.ps1` | Tela | Instalar o Electron em `%LOCALAPPDATA%\Assistente\electron` |
| `brain/chat.py`, `brain/api.py` | Integração | Modo de voz |
| `voice/settings.py` | Integração | Portas, caminhos e token |
| `voice/brain_client.py` | Integração | Cliente HTTP do cérebro |
| `voice/ptt.py` | Integração | `PushToTalkGate` |
| `voice/bridge.py` | Integração | `AssistantBridge`: transcrição → cérebro → fala e mensagens para a tela |
| `voice/server.py` | Integração | FastAPI, WebRTC e a pipeline; comando `assistente-voz` |
| `voice/selfcheck.py` | Integração | Conversa de ponta a ponta sem microfone |
| `voice/launcher.py` | Integração | Comando `assistente-tela` |
| `pyproject.toml`, `.gitignore`, `README.md` | Integração | Pacotes, comandos e guia |

`voice/__init__.py` é um arquivo vazio, de zero bytes, criado igual pelas trilhas STT e TTS.

---

## Trilha STT

### Task S1: whisper.cpp com Vulkan e o modelo

**Files:** Create `scripts/build-whisper.ps1`, `scripts/get-whisper-model.ps1`, `docs/handoff/stt.md`

**Produces:** `%LOCALAPPDATA%\Assistente\bin\whisper\whisper-server.exe` (e `whisper-cli.exe`, com as DLLs de que precisarem) e `%LOCALAPPDATA%\Assistente\models\whisper\ggml-large-v3-turbo.bin`.

**Fatos conferidos em 14/12/2026:**
- As versões publicadas do whisper.cpp não trazem binário de Windows com Vulkan (só CPU, BLAS e CUDA). É preciso compilar.
- O CMake e o Ninja já vêm nas Ferramentas de Build do Visual Studio 2022 (`C:\BuildTools2022`), mas fora do PATH. Falta só o SDK do Vulkan (winget `KhronosGroup.VulkanSDK`).
- O modelo tem 1.624.555.275 bytes e SHA-256 `1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69`.
- O disco C: tem cerca de 7 GB livres; o D: tem 54 GB.

- [ ] **Step 1:** Conferir o espaço livre. A árvore de compilação e o SDK do Vulkan vão para o D: (`D:\AssistenteBuild`) quando o C: tiver menos de 10 GB livres. Só os executáveis finais e o modelo ficam em `%LOCALAPPDATA%\Assistente`.
- [ ] **Step 2:** `scripts/build-whisper.ps1`: instala o SDK do Vulkan se faltar, clona `ggml-org/whisper.cpp` na tag `v1.9.6`, compila em Release com `GGML_VULKAN=ON` e o servidor, e copia os executáveis. O script pode ser rodado de novo sem refazer o que já está pronto.
- [ ] **Step 3:** `scripts/get-whisper-model.ps1`: baixa o modelo para um arquivo `.part`, confere o tamanho e o SHA-256 e só então renomeia.
- [ ] **Step 4:** Conferir: `whisper-server.exe --help` funciona, e ao carregar o modelo o log cita o Vulkan e a `AMD Radeon RX 9070 XT`.
- [ ] **Step 5:** Se a compilação com Vulkan falhar depois de uma tentativa séria, usar o binário oficial de CPU (`whisper-bin-x64.zip`) como reserva, registrar o motivo em `docs/handoff/stt.md` e seguir.
- [ ] **Step 6:** `git commit -m "build: add whisper.cpp Vulkan build and model scripts"`

### Task S2: Ligar e desligar o whisper-server

**Files:** Create `voice/__init__.py` (vazio), `voice/whisper_server.py`, `tests/fake_whisper.py`; Test `tests/test_whisper_server.py`

**Interfaces — Produces:**
- `class WhisperServerError(Exception)` (mensagem em português, pronta para mostrar)
- `default_exe(data_dir: Path, env: Mapping[str, str] = os.environ) -> Path` (`ASSISTENTE_WHISPER_EXE`, senão `data_dir/bin/whisper/whisper-server.exe`)
- `default_model(data_dir: Path, env: Mapping[str, str] = os.environ) -> Path` (`ASSISTENTE_WHISPER_MODEL`, senão `data_dir/models/whisper/ggml-large-v3-turbo.bin`)
- `class WhisperServer`: `__init__(exe: Path | Sequence[str], model: Path, *, host: str = "127.0.0.1", port: int = 8767, language: str = "pt", use_gpu: bool = True, threads: int | None = None, log_path: Path | None = None)`, `url: str`, `command() -> list[str]`, `start(timeout: float = 90.0) -> None`, `is_running() -> bool`, `stop() -> None`; funciona com `with`
- `main()`: `python -m voice.whisper_server` liga o servidor e espera Ctrl+C

**Regras:** `start` falha com `WhisperServerError` se o executável ou o modelo não existir (dizendo qual script rodar), se a porta já estiver ocupada, se o processo morrer ou se não responder no prazo. `stop` pede para encerrar, espera 5 s, mata se preciso, e pode ser chamado duas vezes. A saída do processo vai para `log_path`. `tests/fake_whisper.py` é um servidor HTTP pequeno, em Python, que aceita os mesmos argumentos e responde em `/inference`.

- [ ] **Step 1: Testes que falham**

```python
def test_missing_exe_explains_what_to_run(tmp_path):
    with pytest.raises(WhisperServerError, match="build-whisper"):
        WhisperServer(tmp_path / "nada.exe", tmp_path / "m.bin").start()

def test_start_waits_until_ready_and_stop_kills(tmp_path, free_port, fake_model):
    server = WhisperServer([sys.executable, FAKE], fake_model, port=free_port, log_path=tmp_path / "w.log")
    server.start(timeout=20)
    assert server.is_running() and httpx.get(server.url).status_code == 200
    server.stop(); server.stop()
    assert not server.is_running()

def test_process_that_dies_is_reported(tmp_path, free_port, fake_model):
    with pytest.raises(WhisperServerError):
        WhisperServer([sys.executable, FAKE, "--crash"], fake_model, port=free_port).start(timeout=20)

def test_command_has_model_port_and_language(tmp_path):
    cmd = WhisperServer(tmp_path / "w.exe", tmp_path / "m.bin", port=9001).command()
    assert str(tmp_path / "m.bin") in cmd and "9001" in cmd and "pt" in cmd
```

- [ ] **Step 2:** `pytest tests/test_whisper_server.py -v` → FAIL
- [ ] **Step 3:** Implementar. Os nomes das opções vêm do `whisper-server.exe --help` de verdade.
- [ ] **Step 4:** `pytest tests/test_whisper_server.py -v` → 4 passed
- [ ] **Step 5:** `git commit -m "feat: start and stop the local whisper server"`

### Task S3: Serviço de transcrição

**Files:** Create `voice/stt.py`; Test `tests/test_voice_stt.py`

**Interfaces — Produces:**
- `clean_transcript(text: str) -> str` (tira espaços, marcas como `[Música]` e `(risos)`, e frases que o Whisper inventa no silêncio; devolve `""` quando não sobra fala)
- `is_silence(pcm: bytes, threshold: float = ...) -> bool` (PCM de 16 bits)
- `async transcribe_wav(base_url: str, wav: bytes, *, language: str = "pt", prompt: str | None = None, timeout: float = 30.0, session: aiohttp.ClientSession | None = None) -> str`
- `class WhisperServerSTT(SegmentedSTTService)`: `__init__(*, base_url: str = "http://127.0.0.1:8767", language: str = "pt", prompt: str | None = None, timeout: float = 30.0, **kwargs)`; recebe trechos em WAV a 16 kHz

**Regras:**
- O trecho começa em `VADUserStartedSpeakingFrame` e termina em `VADUserStoppedSpeakingFrame`. Quem manda esses quadros é o `PushToTalkGate` da integração; este serviço não usa detector de voz.
- Para cada trecho, `run_stt` termina devolvendo **exatamente um** `TranscriptionFrame`, com `text` vazio quando nada foi entendido (silêncio, frase inventada, erro). Em caso de erro, devolve antes um `ErrorFrame`. A integração depende disso para sair do estado "pensando".
- Trecho em silêncio não é enviado ao servidor.
- `POST {base_url}/inference`, multipart, com o arquivo WAV, `language`, `temperature=0` e `response_format=json`.

- [ ] **Step 1: Testes que falham** (`fake_server` é um servidor HTTP local que guarda o que recebeu e responde `{"text": ...}`)

```python
def test_segment_becomes_transcription(fake_server):
    fake_server.reply = " Que dia é hoje?\n"
    frames = run_segment(WhisperServerSTT(base_url=fake_server.url), speech_pcm(seconds=1.0))
    assert [f.text for f in frames if isinstance(f, TranscriptionFrame)] == ["Que dia é hoje?"]
    assert fake_server.last["language"] == "pt" and fake_server.last["wav_rate"] == 16000

def test_silence_is_not_sent_and_yields_empty_text(fake_server):
    frames = run_segment(WhisperServerSTT(base_url=fake_server.url), bytes(32000))
    assert [f.text for f in frames if isinstance(f, TranscriptionFrame)] == [""] and fake_server.calls == 0

@pytest.mark.parametrize("heard", ["Legendas pela comunidade Amara.org", "[Música]", " (risos) ", "Obrigado por assistir!"])
def test_invented_phrases_are_dropped(heard):
    assert clean_transcript(heard) == ""

def test_real_sentences_survive():
    assert clean_transcript("  Obrigado, pode fechar.  ") == "Obrigado, pode fechar."

def test_server_down_gives_error_and_empty_text():
    down, up = run_segment_both_ways(WhisperServerSTT(base_url="http://127.0.0.1:9", timeout=1), speech_pcm(seconds=1.0))
    assert any(isinstance(f, ErrorFrame) for f in up)  # o erro sobe pela pipeline
    assert [f.text for f in down if isinstance(f, TranscriptionFrame)] == [""]
```

- [ ] **Step 2:** `pytest tests/test_voice_stt.py -v` → FAIL
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** `pytest tests/test_voice_stt.py -v` → todos passam
- [ ] **Step 5:** `git commit -m "feat: add whisper server transcription service"`

### Task S4: Teste do Whisper na RX 9070 XT

**Files:** Create `voice/bench_stt.py`; Modify `docs/handoff/stt.md`

**Produces:** `python -m voice.bench_stt [--wav ARQUIVO] [--cpu]`: liga o `whisper-server`, transcreve o mesmo áudio 5 vezes e mostra o tempo de carga, o tempo por transcrição (mediana e pior) e o texto. Sem `--wav`, gera uma frase em português com a voz do Windows (`System.Speech`), ou usa o `jfk.wav` do whisper.cpp se não houver voz em português.

- [ ] **Step 1:** Implementar e rodar com GPU e com `--cpu`.
- [ ] **Step 2:** Anotar em `docs/handoff/stt.md`: tempos, o trecho do log que prova o Vulkan, o texto reconhecido e os comandos usados. **Meta:** uma frase de 5 segundos transcrita em até 1,5 s com GPU.
- [ ] **Step 3:** `git commit -m "feat: add whisper GPU benchmark"`

---

## Trilha TTS

### Task T1: Texto pronto para falar

**Files:** Create `voice/__init__.py` (vazio), `voice/speech_text.py`; Test `tests/test_speech_text.py`

**Interfaces — Produces:** `clean_for_speech(text: str) -> str`

**Regras:** tira markdown (negrito, títulos, marcadores, tabelas, crases), troca blocos de código por uma frase curta, troca endereços de internet pelo nome do site ("exemplo.com"), tira emojis e o bloco `<painel>...</painel>` se ele chegar, e escreve por extenso o que o Piper leria errado: unidades (`5 V`, `2 A`, `10 kΩ`, `25 °C`), dinheiro (`R$ 10,50`, `US$ 5`), porcentagem e horas (`19:30`). Antes de escrever uma regra para números, conferir como o Piper lê sozinho (`PiperVoice.phonemize`): só entra regra para o que ele lê errado.

- [ ] **Step 1: Testes que falham**

```python
@pytest.mark.parametrize("raw, spoken", [
    ("**Pronto!** Abri o projeto.", "Pronto! Abri o projeto."),
    ("# Título\n- um\n- dois", "Título. um. dois."),
    ("Veja em https://www.exemplo.com/a/b?c=1.", "Veja em exemplo.com."),
    ("Use `pip install x` agora", "Use pip install x agora"),
    ("Fonte de 5 V e 2 A", "Fonte de 5 volts e 2 ampères"),
    ("Custa R$ 10,50", "Custa 10 reais e 50 centavos"),
    ("Subiu 12%", "Subiu 12 por cento"),
    ("Falo 😀 curto", "Falo curto"),
    ("Dito.<painel titulo=\"x\">longo</painel>", "Dito."),
])
def test_clean_for_speech(raw, spoken):
    assert clean_for_speech(raw) == spoken

def test_plain_sentence_is_untouched():
    assert clean_for_speech("Paramos na escolha da fonte.") == "Paramos na escolha da fonte."

def test_code_block_is_not_read():
    assert "import" not in clean_for_speech("Assim:\n```python\nimport os\n```\nPronto.")
```

- [ ] **Step 2:** `pytest tests/test_speech_text.py -v` → FAIL
- [ ] **Step 3:** Implementar. Os textos esperados acima podem ser ajustados nos detalhes de pontuação, desde que cada regra continue coberta.
- [ ] **Step 4:** `pytest tests/test_speech_text.py -v` → todos passam
- [ ] **Step 5:** `git commit -m "feat: clean text before speaking"`

### Task T2: Voz do Piper

**Files:** Create `voice/tts.py`, `docs/handoff/tts.md`; Test `tests/test_voice_tts.py`

**Interfaces — Produces:**
- `DEFAULT_VOICE = "pt_BR-faber-medium"`
- `voices_dir(data_dir: Path) -> Path` (`data_dir/models/piper`)
- `voice_ready(data_dir: Path, voice: str = DEFAULT_VOICE) -> bool`
- `ensure_voice(data_dir: Path, voice: str = DEFAULT_VOICE) -> Path` (baixa `.onnx` e `.onnx.json` se faltarem; erro em português se não houver internet)
- `create_tts(data_dir: Path, *, voice: str = DEFAULT_VOICE, length_scale: float | None = None, **kwargs) -> TTSService` (um `PiperTTSService` do Pipecat com a pasta de vozes certa e `clean_for_speech` aplicado a todo texto antes da fala)
- `synthesize_wav(text: str, data_dir: Path, out_path: Path, *, voice: str = DEFAULT_VOICE) -> float` (segundos gastos)
- `main()`: `python -m voice.tts "frase"` baixa a voz se preciso, grava um WAV em `data_dir/tmp`, mostra o tempo e o caminho

**Regras:** `create_tts` nunca baixa nada sozinho: se a voz faltar, falha com erro em português dizendo para rodar `python -m voice.tts`. Nos testes, o `PiperVoice` é trocado por um falso; nenhum teste carrega o modelo nem acessa a internet.

- [ ] **Step 1: Testes que falham**

```python
def test_missing_voice_explains_what_to_run(tmp_path):
    with pytest.raises(RuntimeError, match="voice.tts"):
        create_tts(tmp_path)

def test_speak_frame_becomes_audio(tmp_path, fake_piper):
    frames = speak(create_tts(tmp_path), "Olá, tudo bem?")
    kinds = [type(f).__name__ for f in frames]
    assert "TTSStartedFrame" in kinds and "TTSAudioRawFrame" in kinds and "TTSStoppedFrame" in kinds

def test_text_is_cleaned_before_synthesis(tmp_path, fake_piper):
    speak(create_tts(tmp_path), "**Fonte** de 5 V")
    assert fake_piper.spoken == ["Fonte de 5 volts"]

def test_voices_live_outside_the_project(tmp_path):
    assert voices_dir(tmp_path) == tmp_path / "models" / "piper"
```

- [ ] **Step 2:** `pytest tests/test_voice_tts.py -v` → FAIL
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** `pytest tests/test_voice_tts.py -v` → todos passam
- [ ] **Step 5:** Rodar `python -m voice.tts "Paramos na escolha da fonte para o servo. Quer continuar de onde parou?"`, ouvir ou conferir o WAV (duração e volume) e anotar em `docs/handoff/tts.md` o tempo até o primeiro áudio e o tempo total. **Meta:** primeiro áudio em até 0,7 s para uma frase de 12 palavras.
- [ ] **Step 6:** `git commit -m "feat: add Piper voice in Brazilian Portuguese"`

---

## Trilha Tela

Os arquivos da página são módulos sem dependências. A lógica que não depende do navegador (protocolo, markdown, níveis de áudio) fica em módulos puros, testados com `node --test screen/test`. O Electron é instalado fora do repositório por `scripts/install-screen.ps1`, e a tela abre com `%LOCALAPPDATA%\Assistente\electron\node_modules\electron\dist\electron.exe screen`.

### Task E1: Janela do Electron

**Files:** Create `screen/package.json`, `screen/main.js`, `screen/preload.js`, `screen/renderer/index.html`, `screen/renderer/styles.css`, `screen/renderer/app.mjs`, `scripts/install-screen.ps1`, `docs/handoff/tela.md`; Test `screen/test/config.test.mjs`

**Produces:**
- Janela única, escura, com o visual do protótipo (cores, tipografia com fonte do sistema no lugar da Sora, botões laterais, legenda, título com estado e projeto). F11 alterna a tela cheia. Só uma instância.
- `window.assistente` (exposto pelo `preload.js`): `config() -> {assistantName, mock}`, `offer(sdp) -> answer`, `sendPhoto(jpegBytes, text) -> {ok}`, `brainGet(path, params) -> json` (só `/projects`, `/facts` e `/usage`), `openExternal(url)` (só `http` e `https`).
- O processo principal lê as variáveis do contrato, guarda o token e faz as chamadas HTTP. Permissão de mídia (microfone e câmera) só para a própria página.
- Modo de autoteste: com `ASSISTENTE_SCREEN_SELFTEST=arquivo.png`, abre em modo simulado, espera 3 s, salva a captura e sai com código 0.

- [ ] **Step 1: Teste que falha** (`loadSettings(env, readFile)` é a função pura que monta as configurações)

```js
test('settings come from the environment with local defaults', () => {
  const s = loadSettings({ LOCALAPPDATA: 'C:/x' }, () => 'tok\n');
  assert.equal(s.voiceUrl, 'http://127.0.0.1:8766');
  assert.equal(s.brainUrl, 'http://127.0.0.1:8765');
  assert.equal(s.token, 'tok');
});
test('only allowed brain paths and http links pass', () => {
  assert.equal(isAllowedBrainPath('/projects'), true);
  assert.equal(isAllowedBrainPath('/pending/1'), false);
  assert.equal(isSafeLink('https://exemplo.com'), true);
  assert.equal(isSafeLink('file:///C:/Windows'), false);
});
```

- [ ] **Step 2:** `node --test screen/test` → FAIL
- [ ] **Step 3:** Implementar. `scripts/install-screen.ps1` fixa a versão exata do Electron (a atual em 14/12/2026 é a 45.7.0).
- [ ] **Step 4:** `node --test screen/test` passa; o autoteste gera um PNG com a esfera visível.
- [ ] **Step 5:** `git commit -m "feat: add Electron window for the assistant"`

### Task E2: Esfera que reage à voz

**Files:** Create `screen/renderer/orb.mjs`, `screen/renderer/audio.mjs`, `screen/renderer/levels.mjs`, `screen/renderer/mock-transport.mjs`; Test `screen/test/levels.test.mjs`

**Produces:**
- `levels.mjs` (puro): `rms(samples) -> number`, `bands(frequencyData, count = 3) -> number[]` (graves, médios e agudos, de 0 a 1), `smooth(previous, next, factor) -> number`.
- `audio.mjs`: um `AnalyserNode` para o microfone e outro para a voz do assistente; `currentLevels(state) -> {amp, bands}` usa o microfone em `listening` e a voz dele em `speaking`.
- `orb.mjs`: o desenho do protótipo, mas com `amp` e `bands` de verdade no lugar da voz simulada. O volume faz a esfera crescer e brilhar; as três faixas de frequência movem as ondas da superfície. Cores por estado: repouso `rgb(111,150,136)`, ouvindo `rgb(159,245,210)`, pensando `rgb(247,232,150)`, falando `rgb(255,132,102)`, mudo `rgb(111,130,125)`. Respeita `prefers-reduced-motion`.
- `mock-transport.mjs`: a mesma interface do transporte de verdade, com uma conversa simulada e áudio gerado por osciladores.

- [ ] **Step 1: Testes que falham**

```js
test('silence is zero and a full-scale tone is loud', () => {
  assert.equal(rms(new Float32Array(256)), 0);
  assert.ok(rms(Float32Array.from({ length: 256 }, (_, i) => Math.sin(i))) > 0.5);
});
test('bands split low, mid and high', () => {
  const data = new Uint8Array(96); data.fill(255, 0, 32);
  const [low, mid, high] = bands(data, 3);
  assert.ok(low > 0.9 && mid === 0 && high === 0);
});
```

- [ ] **Step 2:** `node --test screen/test` → FAIL
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Testes passam; no modo simulado, a esfera muda de cor e pulsa nos quatro estados (conferir pela captura do autoteste em dois momentos).
- [ ] **Step 5:** `git commit -m "feat: orb reacts to both voices"`

### Task E3: Conexão, tecla de falar e legenda

**Files:** Create `screen/renderer/transport.mjs`, `screen/renderer/protocol.mjs`, `screen/renderer/ptt.mjs`; Test `screen/test/protocol.test.mjs`, `screen/test/ptt.test.mjs`

**Produces:**
- `transport.mjs`: cliente WebRTC do contrato (microfone primeiro, canal `assistente`, oferta completa por `window.assistente.offer`, `ping` a cada segundo, nova tentativa a cada 2 s). Interface: `connect()`, `send(message)`, `onMessage(fn)`, `onStatus(fn)`, `localStream`, `remoteStream`, `close()`.
- `protocol.mjs` (puro): `initialState()` e `reduce(state, event) -> state`, onde `event` é uma mensagem do servidor ou um evento local (`connected`, `disconnected`, `muted`). O estado tem `phase` (`offline`, `idle`, `listening`, `thinking`, `speaking`, `muted`), `caption`, `project`, `panel`, `sources`, `pending`, `needsPhoto`.
- `ptt.mjs` (puro): `createPtt({send, isTyping})` com `keyDown(event)`, `keyUp(event)`, `pointerDown()`, `pointerUp()`, `blur()`. Envia `down` uma vez só (ignora a repetição da tecla), envia `up` ao soltar ou ao perder o foco, e não faz nada quando o foco está em um campo de texto ou o microfone está mudo.
- Legenda: em `listening`, "Estou ouvindo."; em `thinking`, o texto transcrito entre aspas; em `speaking`, o texto falado; em `idle`, "Segure a barra de espaço para falar."; sem conexão, "Conectando ao assistente...".
- Esc: fecha o painel; se não houver painel e ele estiver falando, envia `stop`. O botão Mudo desliga a faixa do microfone.

- [ ] **Step 1: Testes que falham**

```js
test('server messages drive phase and caption', () => {
  let s = reduce(initialState(), { type: 'connected' });
  s = reduce(s, { type: 'hello', version: 1, assistant: 'Assistente', project: null });
  s = reduce(s, { type: 'state', state: 'listening' });
  assert.equal(s.phase, 'listening');
  s = reduce(s, { type: 'transcript', text: 'que dia é hoje' });
  s = reduce(s, { type: 'state', state: 'thinking' });
  assert.match(s.caption, /que dia é hoje/);
  s = reduce(s, { type: 'reply', text: 'Hoje é segunda.', project: 'Casa', panel: null, sources: [], pending: null, needs_photo: false, warning: null });
  assert.equal(s.project, 'Casa'); assert.equal(s.caption, 'Hoje é segunda.');
});
test('unknown messages are ignored and disconnect goes offline', () => {
  const s = reduce(initialState(), { type: 'bot-ready' });
  assert.deepEqual(s, initialState());
  assert.equal(reduce(s, { type: 'disconnected' }).phase, 'offline');
});
test('space sends down once and up on release or blur', () => {
  const sent = []; const ptt = createPtt({ send: m => sent.push(m.state), isTyping: () => false });
  ptt.keyDown({ code: 'Space', repeat: false }); ptt.keyDown({ code: 'Space', repeat: true }); ptt.blur();
  assert.deepEqual(sent, ['down', 'up']);
});
test('space while typing in a field is left alone', () => {
  const sent = []; const ptt = createPtt({ send: m => sent.push(m), isTyping: () => true });
  ptt.keyDown({ code: 'Space', repeat: false }); assert.equal(sent.length, 0);
});
```

- [ ] **Step 2:** `node --test screen/test` → FAIL
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Testes passam; a conexão de verdade é conferida contra `screen/dev/echo_server.py` (um servidor mínimo com o `SmallWebRTCTransport` do Pipecat, que devolve o áudio e responde às mensagens), rodado com o Python do ambiente.
- [ ] **Step 5:** `git commit -m "feat: connect the screen to the voice server"`

### Task E4: Painel lateral

**Files:** Create `screen/renderer/markdown.mjs`, `screen/renderer/panels.mjs`, `screen/renderer/camera.mjs`; Test `screen/test/markdown.test.mjs`

**Produces:**
- `markdown.mjs` (puro): `parse(markdown) -> blocos` (títulos, parágrafos, listas, código, tabelas simples, negrito, itálico e links). A página monta os elementos com `textContent`. Links só `http` e `https`, abertos no navegador do usuário por `window.assistente.openExternal`.
- Painel de resposta: abre sozinho quando a resposta traz `panel` ou `sources`; mostra o título, o texto e as fontes. A esfera vai para o lado, como no protótipo. Fecha com o botão, com Esc ou com `{"type": "panel", "action": "close"}`.
- Pedido pendente: cartão com a descrição e os botões Confirmar e Cancelar. Só o clique vale; a voz não confirma.
- `needs_photo`: cartão "Posso tirar uma foto?" com Sim e Não. No Sim, captura um quadro da webcam (lado maior de 1.568 px, JPEG), mostra a foto no painel e envia por `window.assistente.sendPhoto(bytes, "Aqui está a foto.")`.
- Botões laterais: Projetos (`GET /projects`) e Memórias (`GET /facts?q=`, com campo de busca) mostram dados de verdade, só para leitura. Câmera mostra a imagem ao vivo e o botão "Tirar foto e perguntar". Conversas, Tarefas, Rotinas e Navegador abrem um painel curto dizendo em qual etapa chegam.

- [ ] **Step 1: Testes que falham**

```js
test('markdown becomes blocks, never html', () => {
  const blocks = parse('# Opções\n\n- **A**: 5 V\n- B\n\n<script>alert(1)</script>');
  assert.equal(blocks[0].type, 'heading');
  assert.equal(blocks[1].type, 'list'); assert.equal(blocks[1].items.length, 2);
  assert.equal(blocks[2].type, 'paragraph');
  assert.match(JSON.stringify(blocks[2]), /<script>/);   // fica como texto
});
test('only http links survive', () => {
  const [p] = parse('[ok](https://exemplo.com) e [ruim](javascript:alert(1))');
  const links = p.spans.filter(s => s.href);
  assert.deepEqual(links.map(l => l.href), ['https://exemplo.com']);
});
```

- [ ] **Step 2:** `node --test screen/test` → FAIL
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Testes passam; no modo simulado, a conversa de demonstração abre o painel com detalhes, fontes, um pedido pendente e o pedido de foto.
- [ ] **Step 5:** `git commit -m "feat: side panel with details, sources and photos"`

---

## Integração

Feita depois de juntar as quatro trilhas no `master`.

### Task I1: Modo de voz no cérebro

**Files:** Modify `brain/chat.py`, `brain/api.py`; Test `tests/test_voice_mode.py`

**Interfaces — Produces:**
- `ChatEngine.send(conversation_id, text, image_jpeg=None, *, mode: str = "text") -> ChatReply`
- `ChatReply.panel: dict | None = None`
- `split_voice_reply(text: str) -> tuple[str, dict | None]` (parte falada e painel)
- Rota de mensagens: campo de formulário `mode` (`text` ou `voice`; outro valor dá 422)

**Regras:** em `mode=voice`, as instruções ganham o parágrafo do contrato. A parte falada é o texto fora de `<painel>`. Se a parte falada passar de 600 caracteres, o que passar da terceira frase vai para o painel (título "Detalhes"), para ele não falar por minutos. Sem `<painel>` e com resposta curta, `panel` é `None`. No histórico (`messages.text`) fica a resposta inteira. Em `mode=text`, nada muda: os testes da etapa 1 passam sem alteração.

- [ ] **Step 1: Testes que falham**

```python
def test_voice_reply_is_split(engine):
    script(engine, 'Separei três opções. Estão na tela.<painel titulo="Fontes de 5 V">- A\n- B\n- C</painel>')
    reply = engine.send(1, "compara fontes", mode="voice")
    assert reply.text == "Separei três opções. Estão na tela."
    assert reply.panel == {"title": "Fontes de 5 V", "markdown": "- A\n- B\n- C"}

def test_voice_mode_changes_instructions_only_in_voice(engine):
    engine.send(1, "oi", mode="voice"); assert "painel" in system_text(engine)
    engine.send(1, "oi"); assert "painel" not in system_text(engine)

def test_long_spoken_answer_overflows_to_panel(engine):
    script(engine, " ".join(f"Frase número {n} bem comprida para encher o texto falado." for n in range(30)))
    reply = engine.send(1, "explica", mode="voice")
    assert len(reply.text) <= 600 and reply.panel["title"] == "Detalhes"

def test_text_mode_is_unchanged(engine):
    script(engine, "**Oi**")
    reply = engine.send(1, "oi")
    assert reply.text == "**Oi**" and reply.panel is None

def test_route_accepts_mode(client, auth, engine):
    script(engine, "Dito.<painel titulo=\"T\">x</painel>")
    body = client.post("/conversations/1/messages", data={"text": "oi", "mode": "voice"}, headers=auth).json()
    assert body["text"] == "Dito." and body["panel"]["title"] == "T"
    assert client.post("/conversations/1/messages", data={"text": "oi", "mode": "x"}, headers=auth).status_code == 422
```

- [ ] **Step 2:** `pytest tests/test_voice_mode.py -v` → FAIL
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** `pytest -v` → tudo passa
- [ ] **Step 5:** `git commit -m "feat: add voice mode to the brain"`

### Task I2: Tecla de falar e ponte com o cérebro

**Files:** Create `voice/settings.py`, `voice/brain_client.py`, `voice/ptt.py`, `voice/bridge.py`; Test `tests/test_voice_ptt.py`, `tests/test_voice_bridge.py`

**Interfaces — Produces:**
- `VoiceSettings` (dataclass congelada) e `load_voice_settings(env = os.environ) -> VoiceSettings`: `data_dir`, `brain_url`, `token`, `assistant_name`, `voice_port = 8766`, `whisper_port = 8767`, `whisper_exe`, `whisper_model`, `piper_voice`, `electron_exe`, `screen_dir`, `logs_dir`
- `class BrainClient`: `async health() -> bool`, `async start_conversation() -> int`, `async send(conversation_id, text, image: bytes | None = None) -> dict` (sempre `mode=voice`), `async answer_pending(pending_id, accept) -> bool`, `async end_conversation(conversation_id) -> None`, `async close()`
- `class Session`: estado compartilhado (`phase`, `conversation_id`)
- `class PushToTalkGate(FrameProcessor)`: `__init__(session, *, min_hold_secs = 0.25, release_tail_secs = 0.35, max_hold_secs = 60.0)`
- `class AssistantBridge(FrameProcessor)`: `__init__(session, brain: BrainClient, *, assistant_name: str, transcript_timeout_secs = 20.0)`, `async handle_photo(image: bytes, text: str) -> None`

**Regras:**
- O portão transforma `ptt down` e `ptt up` em `VADUserStartedSpeakingFrame` e `VADUserStoppedSpeakingFrame`, seguindo o diagrama de estados do contrato. Toque com menos de `min_hold_secs` não gera nada. Com a tecla presa por `max_hold_secs`, solta sozinho.
- Tecla durante `speaking`: interrompe a fala (`broadcast_interruption`) e passa a ouvir. Tecla durante `thinking`: só o aviso.
- A ponte, ao receber um `TranscriptionFrame`: texto vazio → aviso "Não entendi. Pode repetir?" e `idle`. "pode fechar", "fecha" ou "fecha o painel" → `{"type": "panel", "action": "close"}`, sem chamar o cérebro. Senão → `transcript`, chamada ao cérebro em uma tarefa separada (a pipeline não fica parada), `reply` e `TTSSpeakFrame(text)`.
- `BotStartedSpeakingFrame` → `speaking`; `BotStoppedSpeakingFrame` → `idle`.
- Sem `TranscriptionFrame` em `transcript_timeout_secs`, cérebro fora do ar ou erro HTTP: aviso de erro em português e `idle`.
- `confirm` → `POST /pending/{id}`; fala "Feito." ou "Cancelado, nada foi alterado.".
- Ao conectar: `hello` e `state idle`. Toda mudança de estado gera uma mensagem `state`.

- [ ] **Step 1: Testes que falham** (com `run_test` do Pipecat e um cérebro falso em memória; `msgs(frames)` extrai as mensagens enviadas à tela)

```python
def test_short_tap_is_ignored():
    down = run_gate([ptt("down"), wait(0.05), ptt("up"), wait(0.5)])
    assert not any(isinstance(f, VADUserStartedSpeakingFrame) for f in down)

def test_hold_and_release_brackets_the_speech_with_a_tail():
    down = run_gate([ptt("down"), wait(0.4), ptt("up"), wait(0.6)], min_hold_secs=0.1, release_tail_secs=0.2)
    kinds = [type(f).__name__ for f in down if "VADUser" in type(f).__name__]
    assert kinds == ["VADUserStartedSpeakingFrame", "VADUserStoppedSpeakingFrame"]
    assert states(down) == ["listening", "thinking"]

def test_key_while_thinking_only_warns():
    down = run_gate([ptt("down"), wait(0.3)], phase="thinking", min_hold_secs=0.1)
    assert not any("VADUser" in type(f).__name__ for f in down) and "pensando" in notices(down)[0]

def test_transcription_goes_to_brain_and_is_spoken(brain):
    brain.reply = {"text": "Hoje é segunda.", "project": None, "panel": None, "sources": [], "pending": None, "needs_photo": False, "warning": None}
    down = run_bridge([transcription("que dia é hoje")], brain)
    assert brain.sent == [("que dia é hoje", "voice")]
    assert [m["type"] for m in msgs(down)][:2] == ["transcript", "reply"]
    assert [f.text for f in down if isinstance(f, TTSSpeakFrame)] == ["Hoje é segunda."]

def test_empty_transcription_does_not_call_the_brain(brain):
    down = run_bridge([transcription("")], brain)
    assert brain.sent == [] and "Não entendi" in notices(down)[0] and states(down)[-1] == "idle"

def test_brain_down_returns_to_idle_with_a_notice(brain):
    brain.fail = True
    down = run_bridge([transcription("oi")], brain)
    assert states(down)[-1] == "idle" and any(m.get("level") == "error" for m in msgs(down))

def test_close_command_is_local(brain):
    down = run_bridge([transcription("Pode fechar.")], brain)
    assert brain.sent == [] and {"type": "panel", "action": "close"} in msgs(down)
```

- [ ] **Step 2:** `pytest tests/test_voice_ptt.py tests/test_voice_bridge.py -v` → FAIL
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Os dois arquivos de teste passam
- [ ] **Step 5:** `git commit -m "feat: push-to-talk gate and brain bridge"`

### Task I3: Servidor de voz

**Files:** Create `voice/server.py`, `voice/selfcheck.py`; Test `tests/test_voice_server.py`

**Interfaces — Produces:**
- `create_voice_app(settings: VoiceSettings, *, stt_factory, tts_factory, brain: BrainClient) -> FastAPI` com as rotas do contrato
- `main()`: comando `assistente-voz` (liga o `whisper-server` se não estiver no ar, carrega a voz e serve em `127.0.0.1:8766`)
- `python -m voice.selfcheck [--real-brain]`: uma conversa inteira sem microfone. Um cliente `aiortc` conecta no servidor, "segura a tecla", toca um WAV com uma pergunta (gerado pelo Piper), "solta" e confere se chegaram a transcrição, a resposta e áudio audível. Mostra o tempo entre soltar a tecla e o primeiro som.

**Regras:**
- Pipeline: `transport.input()` → `PushToTalkGate` → `WhisperServerSTT` → `AssistantBridge` → TTS → `transport.output()`. Entrada a 16 kHz, saída a 24 kHz.
- `PipelineWorker` com `idle_timeout_secs=None` (senão o Pipecat encerra a sessão depois de 5 minutos em silêncio) e `enable_rtvi=False` (o protocolo é o nosso). `WorkerRunner` sem capturar Ctrl+C.
- A voz do Piper é carregada uma vez só, na partida, e reaproveitada entre sessões.
- Ao desconectar: encerra a pipeline e fecha a conversa no cérebro.

- [ ] **Step 1: Testes que falham** (com `TestClient` e fábricas falsas)

```python
def test_token_required_except_health(client):
    assert client.get("/health").status_code == 200
    assert client.post("/api/offer", json={"sdp": "x", "type": "offer"}).status_code == 401

def test_health_reports_each_part(client, brain):
    brain.up = False
    assert client.get("/health").json() == {"ok": True, "brain": False, "stt": True, "tts": True}

def test_photo_without_session_is_refused(client, auth):
    r = client.post("/api/photo", data={"text": "olha"}, files={"image": JPEG}, headers=auth)
    assert r.status_code == 409

def test_photo_must_be_jpeg(client, auth, open_session):
    r = client.post("/api/photo", data={"text": "olha"}, files={"image": b"<html>"}, headers=auth)
    assert r.status_code == 415
```

- [ ] **Step 2:** `pytest tests/test_voice_server.py -v` → FAIL
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Testes passam; `python -m voice.selfcheck` termina com sucesso usando o whisper-server e o Piper de verdade e um cérebro falso.
- [ ] **Step 5:** `git commit -m "feat: add voice server"`

### Task I4: Um comando para abrir tudo

**Files:** Create `voice/launcher.py`; Modify `pyproject.toml`, `.gitignore`, `brain/api.py` (`if __name__ == "__main__"`); Test `tests/test_launcher.py`

**Interfaces — Produces:**
- `missing_parts(settings) -> list[str]` (o que falta instalar, com o comando para resolver, em português)
- `class Launcher`: `start()`, `wait()`, `stop()`; só encerra o que ele mesmo abriu
- Comandos: `assistente-tela` (`voice.launcher:main`, com `--mock` e `--sem-janela`), `assistente-voz` (`voice.server:main`), `assistente-backup` (`brain.backup:main`)
- `pyproject.toml`: pacote `voice*`; `cryptography` nas dependências; extra `voice = ["pipecat-ai[webrtc]", "piper-tts"]`

**Regras:** ordem de partida: cérebro (se `GET /health` falhar), whisper-server, servidor de voz, Electron. Cada um tem prazo e mensagem de erro própria. A saída de cada processo vai para `%LOCALAPPDATA%\Assistente\logs`. Quando a janela fecha, ou com Ctrl+C, tudo o que o lançador abriu é encerrado, inclusive processos filhos (`taskkill /T` no Windows).

- [ ] **Step 1: Testes que falham** (processos falsos em Python no lugar dos de verdade)

```python
def test_missing_parts_are_listed_in_portuguese(tmp_path):
    parts = missing_parts(settings_in(tmp_path))
    assert any("build-whisper" in p for p in parts) and any("install-screen" in p for p in parts)

def test_running_brain_is_reused_and_left_running(fake_brain_running, launcher):
    launcher.start(); launcher.stop()
    assert fake_brain_running.alive and launcher.started == ["whisper", "voice", "screen"]

def test_closing_the_window_stops_everything(launcher):
    launcher.start(); launcher.children["screen"].terminate(); launcher.wait(timeout=10)
    assert all(not child.alive for child in launcher.children.values())

def test_failed_part_stops_the_ones_already_started(launcher_with_broken_voice):
    with pytest.raises(LauncherError): launcher_with_broken_voice.start()
    assert all(not child.alive for child in launcher_with_broken_voice.children.values())
```

- [ ] **Step 2:** `pytest tests/test_launcher.py -v` → FAIL
- [ ] **Step 3:** Implementar. Depois, `pip install -e ".[dev,voice]" --no-deps` para registrar os comandos novos.
- [ ] **Step 4:** `pytest -v` → tudo passa; `assistente-tela --mock` abre a janela simulada e fecha limpo.
- [ ] **Step 5:** `git commit -m "feat: add assistente-tela launcher"`

### Task I5: Guia e conferência de ponta a ponta

**Files:** Modify `README.md`; Remove `docs/handoff/` (o conteúdo útil vai para o README)

- [ ] **Step 1:** README, em português simples: o que a etapa 2 instala e onde fica, como abrir (`assistente-tela`), como falar (segurar o espaço), o que cada botão faz, a tabela "Se algo der errado" para voz e tela, as variáveis novas, a cópia de segurança (onde fica, como exportar a chave com `assistente-backup --export-key`, como restaurar) e os resultados medidos.
- [ ] **Step 2:** Conferência de verdade, com tudo ligado pelo lançador: `python -m voice.selfcheck --real-brain` (uma pergunta, menos de US$ 0,05) e a captura da janela conectada. Anotar no README o tempo entre soltar a tecla e o primeiro som. **Meta do projeto:** até 6 segundos, sem pesquisa.
- [ ] **Step 3:** Conferir que nada ficou rodando (`whisper-server`, `python`, `electron`) e que o repositório não ganhou arquivos grandes.
- [ ] **Step 4:** `git commit -m "docs: add voice and screen guide"`

## Aceite

- `python -m pytest -p no:cacheprovider` e `node --test screen/test` passam inteiros.
- `python -m voice.bench_stt` mostra o Vulkan na RX 9070 XT e uma frase de 5 s em até 1,5 s.
- `python -m voice.selfcheck --real-brain` completa uma pergunta e uma resposta falada, em até 6 s entre soltar a tecla e o primeiro som.
- `assistente-tela` abre a janela, a esfera fica em repouso com "Segure a barra de espaço para falar.", e fechar a janela não deixa processos para trás.
- Teste do usuário, com o headset: segurar o espaço, perguntar "que dia é hoje?", soltar, ver a legenda com a pergunta e ouvir a resposta; pedir "compara três fontes de 5 V" e ver o painel abrir com os detalhes e as fontes.

## Diferenças em relação ao projeto aprovado

- **Protocolo próprio no lugar do RTVI.** O projeto diz "Electron ligado ao Pipecat por WebRTC local". Isso continua valendo, mas as mensagens de estado, legenda e painel usam um formato nosso, pequeno, em vez do cliente RTVI do Pipecat. Assim a tela não precisa de nenhuma biblioteca do npm além do Electron.
- **Electron instalado fora da pasta do projeto.** A pasta do projeto fica no OneDrive, e `node_modules` tem milhares de arquivos. O Electron fica em `%LOCALAPPDATA%\Assistente\electron`, como o ambiente Python.
- **"Ele fecha quando você pede".** Fechar o painel por voz funciona com frases diretas ("pode fechar", "fecha o painel"), tratadas no próprio PC. Além disso, há o botão Fechar e a tecla Esc.
- **Botões sem função ainda.** Conversas, Tarefas, Rotinas e Navegador aparecem, mas só avisam em qual etapa chegam. Memórias e Projetos são só para leitura: para esquecer ou criar, o pedido é por voz, e a confirmação é por clique.
- **Sem detector de voz.** O projeto prevê "você aperta uma tecla, fala e ele responde". O trecho falado é marcado pela tecla; o detector de voz do Pipecat só entra com o nome de chamada, na etapa 3.
- **Fonte.** O protótipo usa a fonte Sora, baixada da internet. A tela usa a fonte do sistema, porque a página não carrega nada de fora.
