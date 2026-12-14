// Tela do assistente (Task E1): janela, título, legenda e a esfera do protótipo.
const $ = (id) => document.getElementById(id);
const api = window.assistente;

const STATES = {
  offline: ['conectando', [111, 150, 136], 'Conectando ao assistente...'],
  idle: ['em repouso', [111, 150, 136], 'Segure a barra de espaço para falar.'],
  listening: ['ouvindo', [159, 245, 210], 'Estou ouvindo.'],
  thinking: ['pensando', [247, 232, 150], 'Um instante.'],
  speaking: ['falando', [255, 132, 102], ''],
  muted: ['com microfone desligado', [111, 130, 125], 'Microfone desligado.'],
};

let phase = 'offline';
function setPhase(p, caption) {
  phase = p;
  $('st').textContent = STATES[p][0];
  $('cap').textContent = caption ?? STATES[p][2];
  document.documentElement.style.setProperty('--now', `rgb(${STATES[p][1]})`);
}

// ---- esfera (porte direto do protótipo) ----
const cv = $('orb');
const c = cv.getContext('2d');
const still = matchMedia('(prefers-reduced-motion:reduce)').matches;
let col = [...STATES.offline[1]], amp = 0, cx = 0, cy = 0, rad = 0, W = 0, H = 0;
const N = 760;
const pt = Array.from({ length: N }, (_, i) => {
  const y = 1 - 2 * (i + 0.5) / N, r = Math.sqrt(1 - y * y), a = i * 2.399963;
  return [Math.cos(a) * r, y, Math.sin(a) * r];
});
const size = () => {
  const d = Math.min(devicePixelRatio || 1, 2);
  W = cv.clientWidth; H = cv.clientHeight; cv.width = W * d; cv.height = H * d; c.setTransform(d, 0, 0, d, 0, 0);
};
new ResizeObserver(size).observe(cv); size();
function level(t) {
  if (phase === 'thinking') return 0.12;
  if (phase !== 'listening' && phase !== 'speaking') return 0.03;
  const syl = Math.abs(Math.sin(t * 7.3) * Math.sin(t * 3.1 + 1)), gap = Math.sin(t * 1.3) > -0.75 ? 1 : 0.15;
  return (0.1 + syl * 0.9) * gap * (phase === 'speaking' ? 1 : 0.65);
}
function frame(ms) {
  const t = still ? 2 : ms / 1000, m = W <= 700, o = document.getElementById('app').classList.contains('open');
  amp += (level(t) - amp) * 0.2;
  const pw = Math.min(W * 0.56, 820);
  const tx = o && !m ? (W - pw - 16) / 2 + 20 : W / 2, ty = o && m ? H * 0.17 : H * (m ? 0.41 : 0.42);
  const tr = o ? (m ? H * 0.075 : Math.min((W - pw) * 0.25, H * 0.2)) : Math.min(W * (m ? 0.235 : 0.25), H * 0.27);
  const k = cx && !still ? 0.08 : 1; cx += (tx - cx) * k; cy += (ty - cy) * k; rad += (tr - rad) * k;
  col = col.map((v, i) => v + (STATES[phase][1][i] - v) * 0.07);
  c.clearRect(0, 0, W, H);
  const rgb = col.map(Math.round).join(), g = c.createRadialGradient(cx, cy, 0, cx, cy, rad * (1.7 + amp * 0.5));
  g.addColorStop(0, `rgba(${rgb},${0.16 + amp * 0.22})`); g.addColorStop(1, `rgba(${rgb},0)`);
  c.fillStyle = g; c.fillRect(0, 0, W, H);
  const rot = t * (phase === 'thinking' ? 0.9 : 0.22), cs = Math.cos(rot), sn = Math.sin(rot), base = rad * (0.86 + amp * 0.16);
  const q = pt.map(([x, y, z]) => {
    const w = Math.sin(x * 4 + t * 2.1) + Math.sin(y * 6 - t * 2.7) + Math.sin(z * 5 + t * 1.7), f = Math.sin(y * 16 + t * 9) * amp * 0.07;
    const r = base * (1 + w * (0.025 + amp * 0.085) + f), X = x * cs - z * sn, Z = x * sn + z * cs;
    return [cx + X * r, cy + (y * 0.96 - Z * 0.2) * r, Z];
  });
  c.lineWidth = 0.8;
  for (const [lo, al] of [[-2, 0.1], [0, 0.34]]) {
    c.strokeStyle = `rgba(${rgb},${al + amp * 0.15})`; c.beginPath();
    q.forEach((a, i) => { const b = q.at((i + 21) % N); if (i + 21 < N && (lo ? a[2] < 0 : a[2] >= 0)) { c.moveTo(a[0], a[1]); c.lineTo(b[0], b[1]); } });
    c.stroke();
  }
  c.fillStyle = `rgb(${rgb})`;
  for (const [x, y, z] of q) { c.globalAlpha = 0.15 + (z + 1) * 0.42; const s = 0.7 + (z + 1) * (0.6 + amp * 0.5); c.fillRect(x - s / 2, y - s / 2, s, s); }
  c.globalAlpha = 1;
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

// ---- início ----
const config = await api.config();
$('name').textContent = config.assistantName;
document.title = config.assistantName;
$('note').hidden = !config.mock;
setPhase(config.mock ? 'idle' : 'offline');
$('mic').onclick = () => {
  const on = phase !== 'muted';
  $('mic').setAttribute('aria-pressed', String(on));
  $('cut').toggleAttribute('hidden', !on);
  setPhase(on ? 'muted' : (config.mock ? 'idle' : 'offline'));
};
