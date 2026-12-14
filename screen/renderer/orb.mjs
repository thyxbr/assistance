// A esfera de fios do protótipo, agora movida pelo áudio de verdade:
// o volume (amp) faz crescer e brilhar; graves, médios e agudos movem as ondas.

export const PHASE_COLORS = {
  offline: [111, 150, 136],
  idle: [111, 150, 136],
  listening: [159, 245, 210],
  thinking: [247, 232, 150],
  speaking: [255, 132, 102],
  muted: [111, 130, 125],
  sleeping: [108, 148, 166], // bluish: waiting for its name (the words on top stay readable)
  hearing: [128, 192, 184], // between sleeping and listening: checking the first word
};

/** The words at the top of the window, in Portuguese. */
export const STATE_WORDS = {
  offline: 'conectando',
  idle: 'em repouso',
  sleeping: 'dormindo',
  hearing: 'ouvindo o nome',
  listening: 'ouvindo',
  thinking: 'pensando',
  speaking: 'falando',
  muted: 'com microfone desligado',
};

/** Size and brightness of the sphere per phase (1 = as in the prototype). */
export const PHASE_LOOK = {
  sleeping: { size: 0.72, glow: 0.5 },
  hearing: { size: 0.88, glow: 0.78 },
};

export const lookFor = (phase) => ({ size: 1, glow: 1, ...PHASE_LOOK[phase] });

/**
 * Where the sphere is heading in this phase: {amp, bands, size}. Pure (testable).
 * getLevels is only consulted for the phases that listen or speak.
 * Sleeping ignores the microphone and breathes slowly (still when motion is reduced);
 * hearing follows the microphone lightly, with the same colour family.
 */
export function phaseTarget(phase, t, still, lv) {
  const look = lookFor(phase);
  if (phase === 'listening' || phase === 'speaking') {
    return { amp: Math.max(0.03, lv.amp), bands: lv.bands, size: look.size };
  }
  if (phase === 'hearing') {
    return { amp: Math.max(0.04, lv.amp * 0.35), bands: lv.bands.map((b) => b * 0.3), size: look.size };
  }
  if (phase === 'sleeping') {
    const breath = still ? 0 : Math.sin(t * 0.9); // one breath every ~7 s
    return { amp: 0.03 + 0.012 * breath, bands: [0, 0, 0], size: look.size * (1 + 0.04 * breath) };
  }
  if (phase === 'thinking') return { amp: 0.12 + (still ? 0 : 0.04 * Math.sin(t * 3)), bands: [0, 0, 0], size: look.size };
  return { amp: phase === 'muted' ? 0.01 : 0.03, bands: [0, 0, 0], size: look.size };
}

const N = 760;
const POINTS = Array.from({ length: N }, (_, i) => {
  const y = 1 - 2 * (i + 0.5) / N, r = Math.sqrt(1 - y * y), a = i * 2.399963;
  return [Math.cos(a) * r, y, Math.sin(a) * r];
});

/**
 * createOrb(canvas, { getPhase, getLevels, isPanelOpen })
 * getLevels(phase) -> {amp: 0..1, bands: [low, mid, high]}
 */
export function createOrb(canvas, { getPhase, getLevels, isPanelOpen }) {
  const c = canvas.getContext('2d');
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  let W = 0, H = 0, cx = 0, cy = 0, rad = 0, amp = 0, band = [0, 0, 0], glow = 1;
  let col = [...PHASE_COLORS.offline];
  let running = true;

  const size = () => {
    const d = Math.min(devicePixelRatio || 1, 2);
    W = canvas.clientWidth; H = canvas.clientHeight;
    canvas.width = W * d; canvas.height = H * d; c.setTransform(d, 0, 0, d, 0, 0);
  };
  new ResizeObserver(size).observe(canvas);
  size();

  const NO_LEVELS = { amp: 0, bands: [0, 0, 0] };

  function frame(ms) {
    if (!running) return;
    const phase = getPhase();
    const t = still ? 2 : ms / 1000, m = W <= 700, o = isPanelOpen();
    const listens = phase === 'listening' || phase === 'speaking' || phase === 'hearing';
    const goal = phaseTarget(phase, ms / 1000, still, listens ? getLevels(phase) : NO_LEVELS);
    const look = lookFor(phase);
    amp += (goal.amp - amp) * 0.2;
    band = band.map((b, i) => b + (goal.bands[i] - b) * 0.2);
    glow += (look.glow - glow) * (still ? 1 : 0.06);

    const pw = Math.min(W * 0.56, 820);
    const tx = o && !m ? (W - pw - 16) / 2 + 20 : W / 2, ty = o && m ? H * 0.17 : H * (m ? 0.41 : 0.42);
    const tr = (o ? (m ? H * 0.075 : Math.min((W - pw) * 0.25, H * 0.2)) : Math.min(W * (m ? 0.235 : 0.25), H * 0.27)) * goal.size;
    const k = cx && !still ? 0.08 : 1;
    cx += (tx - cx) * k; cy += (ty - cy) * k; rad += (tr - rad) * k;
    const want = PHASE_COLORS[phase] || PHASE_COLORS.idle;
    col = col.map((v, i) => v + (want[i] - v) * 0.07);

    c.clearRect(0, 0, W, H);
    const rgb = col.map(Math.round).join(), g = c.createRadialGradient(cx, cy, 0, cx, cy, rad * (1.7 + amp * 0.5));
    g.addColorStop(0, `rgba(${rgb},${(0.16 + amp * 0.22) * glow})`); g.addColorStop(1, `rgba(${rgb},0)`);
    c.fillStyle = g; c.fillRect(0, 0, W, H);

    const rot = t * (phase === 'thinking' ? 0.9 : 0.22), cs = Math.cos(rot), sn = Math.sin(rot), base = rad * (0.86 + amp * 0.16);
    const [b0, b1, b2] = band;
    const q = POINTS.map(([x, y, z]) => {
      // Each wave keeps the prototype's shape; its band (low, mid, high) adds up to +60%.
      const w = Math.sin(x * 4 + t * 2.1) * (0.8 + b0 * 0.6) + Math.sin(y * 6 - t * 2.7) * (0.8 + b1 * 0.6) + Math.sin(z * 5 + t * 1.7) * (0.8 + b2 * 0.6);
      const f = Math.sin(y * 16 + t * 9) * amp * (0.04 + b2 * 0.05);
      const r = base * (1 + w * (0.025 + amp * 0.07) + f), X = x * cs - z * sn, Z = x * sn + z * cs;
      return [cx + X * r, cy + (y * 0.96 - Z * 0.2) * r, Z];
    });
    c.lineWidth = 0.8;
    for (const [lo, al] of [[-2, 0.1], [0, 0.34]]) {
      c.strokeStyle = `rgba(${rgb},${(al + amp * 0.15) * glow})`; c.beginPath();
      q.forEach((a, i) => {
        const b = q.at((i + 21) % N);
        if (i + 21 < N && (lo ? a[2] < 0 : a[2] >= 0)) { c.moveTo(a[0], a[1]); c.lineTo(b[0], b[1]); }
      });
      c.stroke();
    }
    c.fillStyle = `rgb(${rgb})`;
    for (const [x, y, z] of q) {
      c.globalAlpha = (0.15 + (z + 1) * 0.42) * glow;
      const s = 0.7 + (z + 1) * (0.6 + amp * 0.5);
      c.fillRect(x - s / 2, y - s / 2, s, s);
    }
    c.globalAlpha = 1;
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);

  return {
    /** Ponto dentro da esfera? (para clicar e segurar) */
    contains(x, y) { return (x - cx) ** 2 + (y - cy) ** 2 <= (rad * 1.1) ** 2; },
    stop() { running = false; },
  };
}
