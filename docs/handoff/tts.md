# Handoff: trilha TTS (Piper em português do Brasil)

## O que foi instalado e onde

- Voz `pt_BR-faber-medium` baixada de Hugging Face `rhasspy/piper-voices` (aprovado pelo usuário):
  - `%LOCALAPPDATA%\Assistente\models\piper\pt_BR-faber-medium.onnx` (63.221.984 bytes)
  - `%LOCALAPPDATA%\Assistente\models\piper\pt_BR-faber-medium.onnx.json` (6.257 bytes)
- Nenhum pacote Python novo (piper-tts 1.9.1 e pipecat 1.18.0 já estavam no venv).
- Para repetir: `python -m voice.tts` (baixa se faltar; não baixa de novo se já existir).
- WAVs de teste ficam em `%LOCALAPPDATA%\Assistente\tmp\tts-*.wav` (fora do repositório).

## Interfaces entregues

- `voice/speech_text.py`: `clean_for_speech(text) -> str` (puro, sem pipecat).
- `voice/tts.py`: `DEFAULT_VOICE`, `voices_dir`, `voice_ready`, `ensure_voice`, `create_tts`, `synthesize_wav`, `main`.
- `create_tts(data_dir, voice=..., length_scale=None, **kwargs)` devolve um `PiperTTSService` do Pipecat com
  `text_transforms=[("*", clean_for_speech)]`. Se o chamador passar `text_transforms`, a limpeza entra por último.
  Nunca baixa: se a voz faltar, levanta `RuntimeError` em português mandando rodar `python -m voice.tts`.
- Se a limpeza deixar só espaços (por exemplo, a fala era só um emoji), o Pipecat não sintetiza nada e não emite áudio.
- `voice/__init__.py` está vazio (0 bytes), igual ao da trilha STT.
- `import voice.tts` importa `piper_tts` e `pipecat` na hora (o `import pipecat` imprime um banner no stdout; o
  Pipecat também emite um `DeprecationWarning` por usar o alias `piper`, inofensivo).

## Números medidos (CPU, esta máquina, voz já em disco)

Frase de 12 palavras ("Paramos na escolha da fonte para o servo. Quer continuar de onde parou?"):

| medida | valor |
|---|---|
| carregar o modelo (uma vez, na criação do serviço) | 0,55 a 0,59 s |
| primeiro pedaço de áudio depois de carregado | 0,25 a 0,28 s |
| síntese total | 0,36 a 0,51 s |
| duração do áudio | 4,15 s (22050 Hz, mono) |
| volume | RMS ~5400, pico 32767 (2 amostras no limite): não está mudo nem cortado |

Meta de 0,7 s para o primeiro áudio: **atingida** (0,25 s). Frase longa de teste com números/unidades/URL
(13,4 s de áudio): primeiro pedaço em 0,61 s, total 0,93 s. O Piper sintetiza frase por frase, então o primeiro
pedaço depende do tamanho da primeira frase; respostas que começam com uma frase curta saem mais rápido.
O carregamento do modelo (0,6 s) deve acontecer ao abrir o servidor de voz, não na primeira fala.
Medido só com o script; não medi a latência dentro de um pipeline com WebRTC (isso é da integração).
Sem GPU/CUDA, como pedido.

## Regras de fala que foram necessárias

Conferi com `PiperVoice.phonemize` o que o Piper lê sozinho. Lê certo: inteiros, decimais com vírgula
(`3,5`), milhares com ponto (`1.234`), datas (`10/12/2026`), frações (`3/4`), `+`, `=`, `Wi-Fi`, `USB`.
Lê errado, por isso há regra: unidades (`5 V` vira "cinco vê", `°C`, `kΩ`, `Hz`, `mm`, `GB`, `km/h`),
dinheiro (`R$ 10,50`), `&` (vira "é"), decimal com ponto (`3.5` vira "três cinco"), `5h`.

Regras ativas: markdown (negrito, itálico, riscado, títulos, listas, citações, tabelas, linhas, crases); bloco de
código vira "Tem um trecho de código aqui."; links ficam só com o texto; endereços viram o site sem `www`
(`exemplo.com`, a pontuação final é mantida); emojis saem; `<painel>...</painel>` (inclusive sem fechar) sai;
milhares sem ponto; `3.5` vira `3,5` (versões como `1.2.3` ficam); dinheiro (`R$`, `US$`, com "mil"/"milhão");
horas (`19:30` vira "19 e 30", `19:00` vira "19 horas", `1:00` vira "uma hora", `8h30`); `%` vira "por cento";
unidades com singular/plural (`1 V` é "volt", `5 V` é "volts"); `&` vira "e". Linhas de título, lista e tabela
ganham ponto final para a voz fazer pausa.

## Problemas conhecidos

- Siglas e nomes em inglês ficam por conta do espeak (`SG90` é lido "ésse gê noventa", `Arduino` ok). O nome do
  assistente não foi testado (ainda não é conhecido). Se soar errado, dá para criar uma tabela de pronúncias na
  integração.
- Uma unidade de uma letra maiúscula depois de um número (`5 A`, `5 V`, `5 W`) é sempre lida como unidade; a
  frase "são 5 A seguir" seria lida errado (caso raro, maiúscula no meio da frase).
- Gênero: `1 g`/`2 g` não foram incluídos (o Piper diz "um grama"); `1:00`/`2:00` são tratados ("uma hora").
- Não ouvi o áudio: conferi duração, volume e fonética. Vale uma escuta rápida do usuário.
