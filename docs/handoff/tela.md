# Entrega da trilha Tela (Tasks E1 a E4)

## Instalação

- `powershell -ExecutionPolicy Bypass -File scripts\install-screen.ps1`
- Instala o Electron **45.7.0** (versão exata, `npm view electron version` em 14/12/2026) em
  `%LOCALAPPDATA%\Assistente\electron` (371 MB). Pode rodar de novo: se a versão certa já estiver lá, sai sem baixar.
- **Atenção:** desde o Electron 45 o `npm install` não baixa mais o programa (o pacote não tem mais
  `postinstall`). O script roda o `node_modules\electron\install.js` do próprio pacote, que baixa o zip
  oficial do GitHub, confere o SHA-256 pelo `checksums.json` e extrai em `dist\`. O zip fica em
  `DATA\tmp\electron-cache` e é apagado no fim (`-KeepCache` mantém).
- Confere o espaço livre antes (pede 1 GB). Nada de `node_modules` dentro do repositório.
- Executável: `%LOCALAPPDATA%\Assistente\electron\node_modules\electron\dist\electron.exe`.

## Como rodar

| Modo | Comando |
| --- | --- |
| Real | `"<DATA>\electron\node_modules\electron\dist\electron.exe" "<repo>\screen"` |
| Simulado | o mesmo, com `ASSISTENTE_SCREEN_MOCK=1` (conversa de demonstração com painel, fontes, pedido pendente e pedido de foto; a tecla de falar também responde) |
| Autoteste | `ASSISTENTE_SCREEN_SELFTEST=C:\caminho\captura.png` (modo simulado, espera 3 s, salva com `webContents.capturePage`, sai com 0; sai com 1 se falhar ou passar de 33 s) |
| Conferência WebRTC | ver abaixo |
| Testes | `node --test screen/test` (47 testes, Node 26, sem pacotes) |

Variáveis extras, só para desenvolvimento (não fazem parte do contrato):
- `ASSISTENTE_SCREEN_SELFTEST_DELAY_MS`: muda os 3 s do autoteste (usei 900, 1700, 10000 e 16000 para ver os outros momentos).
- `ASSISTENTE_SCREEN_FAKE_MEDIA=1`: microfone e câmera falsos do Chromium, sem pedir permissão.
- `ASSISTENTE_SCREEN_VERBOSE=1`: o log também sai no terminal (no modo simulado sempre sai).

Log: `DATA\logs\screen.log` (estados, "conectado", tempo do ICE, erros da página). `userData` do Chromium:
`DATA\electron-data` (o autoteste usa `DATA\electron-data-selftest`, para não brigar com uma janela aberta).

## Conferência WebRTC com o Pipecat (feita em 14/12/2026 neste PC)

```
set ASSISTENTE_TOKEN=<um token qualquer>
<venv>\Scripts\python.exe screen\dev\echo_server.py --port 8799
node screen\dev\webrtc-check.mjs --port 8799 --out <pasta>
```

`echo_server.py` é um servidor mínimo (FastAPI + `SmallWebRTCRequestHandler` + `SmallWebRTCTransport` +
`PipelineWorker(idle_timeout_secs=None, enable_rtvi=False)` + `WorkerRunner(handle_sigint=False)`), com o
mesmo `/api/offer` e o mesmo token do contrato. Ele grava o microfone enquanto a tecla está segurada e, ao
soltar, manda `thinking` → `transcript` → `reply` → `speaking`, devolve a gravação como voz do assistente e volta
a `idle`. Não importa `voice/` nem `brain/`. `webrtc-check.mjs` abre a tela de verdade com o microfone falso do
Chromium e `--remote-debugging-port`, segura o espaço pelo protocolo do DevTools e mede o áudio dentro da página.

Resultado:
- ICE `complete` em **139 ms**; canal de dados aberto e "conectado" **2,1 s** depois de abrir o Electron.
- `ptt down` → `ouvindo`; `ptt up` → `pensando` com a legenda da transcrição; `reply` → `falando`; fim → `em repouso`.
- Microfone chegou no Pipecat como `InputAudioRawFrame` a **16000 Hz**; a voz devolvida chegou na página
  (RMS de pico 0,12 no WebAudio) e a esfera se deformou com ela (captura "falando").
- **Nenhum erro de ICE.** Não vi aviso do Firewall do Windows, mas eu não enxergo janelas do sistema: na
  primeira vez que o `python.exe` do ambiente abrir portas UDP do aiortc, o Windows pode perguntar. Se
  perguntar, basta permitir só em rede privada (tudo é 127.0.0.1).

Também conferi pelo DevTools, no modo simulado com câmera falsa: Confirmar envia `confirm` e o cartão some;
"Posso tirar uma foto?" → Sim tira a foto e envia; Projetos e Memórias (com busca) mostram os dados;
Câmera mostra a imagem ao vivo e "Tirar foto e perguntar" envia; Rotinas/Navegador/Tarefas/Conversas dizem a etapa;
Esc fecha o painel e, sem painel, para a fala; Mudo bloqueia a tecla; segurar a esfera com o mouse funciona;
toque rápido (100 ms) não vira pergunta (no simulado; no real quem decide é o servidor).

## Superfície IPC (`window.assistente`, exposto por `screen/preload.js`)

| Função | O que faz no processo principal |
| --- | --- |
| `config()` | `{assistantName, mock}` |
| `offer({sdp, type:'offer', pc_id?, restart_pc?})` | `POST {voiceUrl}/api/offer` com o token; devolve `{sdp, type, pc_id}`; erro HTTP vira exceção |
| `sendPhoto(bytes, text)` | confere JPEG (`FF D8`) e ≤ 10 MB; `POST {voiceUrl}/api/photo` multipart (`image` = `foto.jpg`, `text`); devolve `{ok, status}` |
| `brainGet(path, params)` | só `/projects`, `/facts`, `/usage`; só parâmetros texto; `GET {brainUrl}{path}?...` com o token |
| `openExternal(url)` | só `http`/`https`, abre no navegador do usuário |
| `log(text)` | escreve no `screen.log` (extra, não estava no plano) |

Todo pedido IPC confere que veio da página `app://screen/`. O token nunca vai para a página.

## Segurança

- Página servida por um protocolo próprio `app://screen/` (só arquivos de `screen/renderer`), CSP estrita
  (`default-src 'none'`, `script-src 'self'`, `connect-src 'none'`), sem nada da internet (fonte do sistema no lugar da Sora).
- `contextIsolation`, `sandbox`, sem `nodeIntegration`; navegação, redirecionamento, `window.open` e `<webview>` bloqueados.
- Permissão de mídia (microfone/câmera) só para `app://screen`; o resto é negado.
- Texto do servidor/modelo/memória entra só por `textContent`; o markdown vira blocos (`markdown.mjs`), links só http/https.
- Uma instância só; F11 alterna a tela cheia.

## O que o integrador precisa saber

- A página pede o microfone **antes** da oferta. Sem microfone, mostra "Não consegui abrir o microfone..." e tenta de novo a cada 2 s.
- Cada nova tentativa manda uma oferta nova **sem `pc_id`** (o servidor deve encerrar a sessão anterior, como no contrato).
- A ordem `notice` → `state idle` ou `state idle` → `notice` funciona dos dois jeitos: o aviso fica na legenda até o próximo `listening`/`reply`.
- Resposta com `panel`, `sources`, `pending` ou `needs_photo` abre o painel; resposta sem nada disso mantém o painel como estava.
- `{"type":"panel","action":"close"}` fecha o painel e descarta cartões pendentes na tela (o pedido continua no cérebro).
- Recusar a foto ("Não") não manda nada ao servidor (o contrato não tem mensagem para isso); só mostra "Tudo bem, sem foto.".
- Mudo: desliga a faixa do microfone (`track.enabled = false`) e a tecla não manda nada; se a tecla estava segurada, manda `up` antes.
- Esc: com painel aberto, fecha o painel; sem painel e "falando", manda `{"type":"stop"}`.
- Se o servidor de voz responder com `pc_id`, a tela guarda só para log; ela não reaproveita.

## Pontos do contrato que achei ambíguos (não mudei nada)

1. Não há mensagem para "o usuário recusou a foto"; tratei só na tela.
2. Fechar o painel na tela não avisa o servidor. Se o servidor quiser saber, seria uma mensagem nova.
3. O contrato não diz se `reply` sem `panel` deve fechar o painel antigo; escolhi manter aberto.

## Instalado/baixado

- Electron 45.7.0 em `%LOCALAPPDATA%\Assistente\electron` (371 MB, 13 pacotes npm + `dist\`). Zip apagado.
- Dados de desenvolvimento em `%LOCALAPPDATA%\Assistente\tmp\screen-dev` (logs do autoteste; pode apagar).
