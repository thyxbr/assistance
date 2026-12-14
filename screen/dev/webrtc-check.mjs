// Conferência de desenvolvimento: a tela de verdade conectada ao echo_server.py por WebRTC.
// Usa o microfone falso do Chromium e o protocolo do DevTools para "segurar o espaço".
//
//   1) python screen\dev\echo_server.py --port 8799   (com ASSISTENTE_TOKEN definido)
//   2) node screen\dev\webrtc-check.mjs --port 8799 --out <pasta para as capturas>
//
// Variáveis: ASSISTENTE_TOKEN (o mesmo do servidor), ASSISTENTE_ELECTRON_EXE (opcional).
import { spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const args = Object.fromEntries(process.argv.slice(2).reduce((acc, a, i, all) => {
  if (a.startsWith('--')) acc.push([a.slice(2), all[i + 1]]);
  return acc;
}, []));
const port = Number(args.port || 8799);
const debugPort = Number(args['debug-port'] || 9333);
const outDir = args.out || mkdtempSync(path.join(tmpdir(), 'tela-check-'));
const token = process.env.ASSISTENTE_TOKEN;
if (!token) { console.error('Defina ASSISTENTE_TOKEN (o mesmo do servidor de eco).'); process.exit(2); }
const screenDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const exe = process.env.ASSISTENTE_ELECTRON_EXE
  || path.join(process.env.LOCALAPPDATA, 'Assistente', 'electron', 'node_modules', 'electron', 'dist', 'electron.exe');
const dataDir = mkdtempSync(path.join(tmpdir(), 'tela-dados-'));
mkdirSync(outDir, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const report = [];
const note = (line) => { console.log(line); report.push(line); };

const child = spawn(exe, [screenDir, `--remote-debugging-port=${debugPort}`], {
  env: {
    ...process.env,
    ASSISTENTE_DATA_DIR: dataDir,
    ASSISTENTE_VOICE_URL: `http://127.0.0.1:${port}`,
    ASSISTENTE_SCREEN_FAKE_MEDIA: '1',
    ASSISTENTE_SCREEN_VERBOSE: '1',
    ASSISTENTE_SCREEN_MOCK: '',
    ASSISTENTE_SCREEN_SELFTEST: '',
  },
  stdio: ['ignore', 'inherit', 'inherit'],
});

async function pageSocket() {
  for (let i = 0; i < 60; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json();
      const page = list.find((t) => t.type === 'page' && t.url.startsWith('app://screen'));
      if (page) return page.webSocketDebuggerUrl;
    } catch { /* ainda abrindo */ }
    await sleep(250);
  }
  throw new Error('a janela não apareceu no DevTools');
}

let ws; let nextId = 1; const waiting = new Map();
function cdp(method, params = {}) {
  const id = nextId++;
  ws.send(JSON.stringify({ id, method, params }));
  return new Promise((resolve, reject) => waiting.set(id, { resolve, reject }));
}
async function evaluate(expression) {
  const r = await cdp('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails));
  return r.result.value;
}
async function shot(name) {
  const r = await cdp('Page.captureScreenshot', { format: 'png' });
  const file = path.join(outDir, `${name}.png`);
  writeFileSync(file, Buffer.from(r.data, 'base64'));
  note(`captura: ${file}`);
}
async function waitFor(expr, ms) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try { if (await evaluate(expr)) return true; } catch { /* página ainda carregando */ }
    await sleep(100);
  }
  return false;
}
const key = (type) => cdp('Input.dispatchKeyEvent', { type, key: ' ', code: 'Space', windowsVirtualKeyCode: 32, nativeVirtualKeyCode: 32 });
const stateWord = () => evaluate("document.getElementById('st').textContent");
// Peak RMS over 1.5 s of a stream as WebAudio sees it.
const rmsOf = (streamExpr) => `new Promise(async (resolve) => {
  const s = ${streamExpr};
  if (!s || !s.getAudioTracks().length) return resolve(-1);
  const ctx = new AudioContext(); const a = ctx.createAnalyser(); a.fftSize = 2048;
  ctx.createMediaStreamSource(s).connect(a);
  const buf = new Float32Array(a.fftSize); let peak = 0; let n = 0;
  const t = setInterval(() => { a.getFloatTimeDomainData(buf); let sum = 0; for (const v of buf) sum += v * v;
    peak = Math.max(peak, Math.sqrt(sum / buf.length)); if (++n >= 15) { clearInterval(t); ctx.close(); resolve(peak); } }, 100);
})`;

let ok = false;
try {
  ws = new WebSocket(await pageSocket());
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.id && waiting.has(m.id)) { waiting.get(m.id).resolve(m.result || {}); waiting.delete(m.id); }
  };
  const t0 = Date.now();
  const connected = await waitFor("document.getElementById('st').textContent !== 'conectando'", 20000);
  note(`conectado: ${connected} em ${Date.now() - t0} ms; estado "${await stateWord()}"`);
  await shot('1-conectado');
  await key('keyDown');
  const listening = await waitFor("document.getElementById('st').textContent === 'ouvindo'", 3000);
  note(`segurando o espaço -> ouvindo: ${listening}`);
  const micStream = "(await navigator.mediaDevices.getUserMedia({audio:true}))";
  note(`volume do microfone falso no WebAudio (RMS de pico): ${(await evaluate(rmsOf(micStream))).toFixed(4)}`);
  await sleep(1000);
  await shot('2-ouvindo');
  await key('keyUp');
  const thinking = await waitFor("document.getElementById('st').textContent === 'pensando'", 3000);
  note(`soltou -> pensando: ${thinking}; legenda "${await evaluate("document.getElementById('cap').textContent")}"`);
  const speaking = await waitFor("document.getElementById('st').textContent === 'falando'", 5000);
  note(`resposta -> falando: ${speaking}`);
  const rms = await evaluate(rmsOf("document.getElementById('voice').srcObject"));
  note(`volume da voz dele no WebAudio (RMS de pico): ${rms.toFixed(4)}`);
  await shot('3-falando');
  const idle = await waitFor("document.getElementById('st').textContent === 'em repouso'", 10000);
  note(`fim da fala -> em repouso: ${idle}`);
  const stats = await (await fetch(`http://127.0.0.1:${port}/dev/stats`, { headers: { Authorization: `Bearer ${token}` } })).json();
  note(`servidor: ${stats.audio_frames} quadros de microfone a ${stats.sample_rate} Hz; ${stats.echoed_frames} devolvidos; mensagens recebidas ${JSON.stringify(stats.received)}`);
  ok = connected && listening && thinking && speaking && idle && rms > 0.001 && stats.audio_frames > 0;
} catch (err) {
  note(`erro: ${err.message}`);
} finally {
  try { ws && ws.close(); } catch { /* fechado */ }
  child.kill();
  spawn('taskkill', ['/T', '/F', '/PID', String(child.pid)], { stdio: 'ignore' });
  writeFileSync(path.join(outDir, 'relatorio.txt'), report.join('\n'), 'utf8');
  note(ok ? 'RESULTADO: a tela conversou com o Pipecat por WebRTC.' : 'RESULTADO: falhou (veja acima).');
  await sleep(500);
  process.exit(ok ? 0 : 1);
}
