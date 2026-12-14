// Transporte simulado (ASSISTENTE_SCREEN_MOCK=1): a mesma interface do transporte de
// verdade (transport.mjs), com uma conversa de demonstração e "vozes" feitas por osciladores.
// Nada aqui fala com servidor algum.

const DEMO_PANEL = {
  title: 'Fontes de 5 V para a bancada',
  markdown: [
    '## Comparação',
    '',
    '| Fonte | Corrente | Preço |',
    '| --- | --- | --- |',
    '| Fonte A | 2 A | R$ 35 |',
    '| Fonte B | 3 A | R$ 49 |',
    '| Fonte C | 5 A | R$ 89 |',
    '',
    '- **Fonte B**: aguenta os três servos pequenos com folga.',
    '- *Fonte A*: serve só para um servo.',
    '- Fonte C: sobra corrente, mas é a maior.',
    '',
    'Veja também o [guia de alimentação](https://example.com/guia-5v).',
    '',
    '<script>alert("isto aparece como texto")</script>',
  ].join('\n'),
};

const DEMO_SOURCES = [
  { title: 'Guia de alimentação para servos', url: 'https://example.com/servos' },
  { title: 'Tabela de fontes 5 V', url: 'https://example.com/fontes' },
];

const MOCK_PROJECTS = [
  { id: 1, name: 'Eletrônica', goal: 'Aprender e montar os primeiros circuitos', last_point: 'Você terminou o LED com brilho variável.', next_step: 'Escolher a fonte para o servo.' },
  { id: 2, name: 'Inglês', goal: 'Conversar melhor em viagens', last_point: 'Vocês praticaram pedidos em restaurante.', next_step: 'Treinar os sons de “ship” e “sheep”.' },
  { id: 3, name: 'Casa', goal: 'Manutenção e compras', last_point: '', next_step: '' },
];
const MOCK_FACTS = [
  { fact_id: 5, text: 'Gosta de explicação curta, com exemplo', project: 'Geral', date: '2026-12-01' },
  { fact_id: 4, text: 'Usa fonte de 5 V na bancada', project: 'Eletrônica', date: '2026-12-03' },
  { fact_id: 3, text: 'Troca os sons de “ship” e “sheep”', project: 'Inglês', date: '2026-12-05' },
  { fact_id: 2, text: 'Filtro do ar trocado em novembro', project: 'Casa', date: '2026-11-20' },
];

// Rotinas e avisos de exemplo, em memória: os botões do painel funcionam de verdade aqui.
const pad = (n) => String(n).padStart(2, '0');
function localIso(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:00`;
}
const inMinutes = (m) => localIso(new Date(Date.now() + m * 60000));
const tomorrowAt = (hour) => { const d = new Date(); d.setDate(d.getDate() + 1); d.setHours(hour, 0, 0, 0); return localIso(d); };

const mockRoutines = [
  { id: 1, kind: 'reminder', title: 'Treinar', text: 'Hora de treinar.', schedule: 'hoje às 19:30', next_run_at: inMinutes(90), status: 'active', pause_reason: null, last_run_at: null, last_result: null, error_count: 0 },
  { id: 2, kind: 'task', title: 'Resumo de tecnologia', text: 'Faça um resumo das notícias de tecnologia.', schedule: 'todo dia às 08:00', next_run_at: tomorrowAt(8), status: 'active', pause_reason: null, last_run_at: null, last_result: null, error_count: 0 },
  { id: 3, kind: 'watch', title: 'Nova versão do Godot', text: 'Avise se sair uma versão nova.', schedule: 'a cada 60 minutos', next_run_at: inMinutes(25), status: 'paused', pause_reason: 'Pausada depois de três erros seguidos.', last_run_at: null, last_result: null, error_count: 3 },
];
const mockNotices = [
  { id: 11, routine_id: null, kind: 'reminder', title: 'Beber água', text: 'Hora de beber água.', panel: null, due_at: inMinutes(-50), missed: false, status: 'waiting' },
  { id: 12, routine_id: null, kind: 'reminder', title: 'Ligar para o dentista', text: 'Ligar para o dentista.', panel: null, due_at: inMinutes(-60 * 20), missed: true, status: 'waiting' },
];
const noticeListeners = [];
const notifyNotices = () => noticeListeners.forEach((fn) => fn(mockNotices.filter((n) => n.status === 'waiting').length));

/** Dados de exemplo no lugar do cérebro (só no modo simulado). */
export async function mockBrainGet(path, params = {}) {
  if (path === '/routines') return mockRoutines.filter((r) => r.status === 'active' || r.status === 'paused').map((r) => ({ ...r }));
  if (path === '/notices') return mockNotices.filter((n) => n.status === (params.status === 'due' ? 'pending' : 'waiting')).map((n) => ({ ...n }));
  if (path === '/routines/status') {
    return {
      quiet_hours: { enabled: true, start: '22:00', end: '07:00', now_quiet: false },
      spent_today_usd: 0.12, daily_limit_usd: 1, limit_reached: false,
      active: mockRoutines.filter((r) => r.status === 'active').length,
      waiting: mockNotices.filter((n) => n.status === 'waiting').length,
    };
  }
  if (path === '/projects') return MOCK_PROJECTS;
  if (path === '/usage') return { month_usd: 1.23, limit_usd: 20 };
  if (path === '/facts') {
    const q = String(params.q || '').toLowerCase();
    return MOCK_FACTS.filter((f) => !q || `${f.text} ${f.project}`.toLowerCase().includes(q));
  }
  throw new Error('caminho não permitido');
}

/** O mesmo contrato de window.assistente.brainPost: {ok, status, body}. Só os caminhos permitidos. */
export async function mockBrainPost(path) {
  let m = /^\/routines\/(\d+)\/(pause|resume|cancel)$/.exec(path);
  if (m) {
    const r = mockRoutines.find((x) => x.id === Number(m[1]));
    if (!r) return { ok: false, status: 404, body: null };
    const to = { pause: 'paused', resume: 'active', cancel: 'cancelled' }[m[2]];
    const valid = (m[2] === 'pause' && r.status === 'active') || (m[2] === 'resume' && r.status === 'paused') || (m[2] === 'cancel' && (r.status === 'active' || r.status === 'paused'));
    if (!valid) return { ok: false, status: 409, body: null };
    r.status = to;
    r.pause_reason = to === 'paused' ? 'Pausada por você.' : null;
    return { ok: true, status: 200, body: { ok: true, routine: { ...r } } };
  }
  m = /^\/notices\/(\d+)\/dismiss$/.exec(path);
  if (m) {
    const n = mockNotices.find((x) => x.id === Number(m[1]));
    if (!n) return { ok: false, status: 404, body: null };
    n.status = 'dismissed';
    notifyNotices();
    return { ok: true, status: 200, body: { ok: true } };
  }
  if (path === '/notices/dismiss-all') {
    let count = 0;
    for (const n of mockNotices) if (n.status === 'waiting') { n.status = 'dismissed'; count += 1; }
    notifyNotices();
    return { ok: true, status: 200, body: { dismissed: count } };
  }
  return { ok: false, status: 404, body: null };
}

function reply(text, extra = {}) {
  return {
    type: 'reply', text, project: null, panel: null, sources: [], pending: null,
    needs_photo: false, warning: null, ...extra,
  };
}

const CALIBRATION_STEPS = [
  { heard: 'Thyx', ok: true }, { heard: 'Tics', ok: false }, { heard: 'Thix', ok: true },
  { heard: 'Tics', ok: false }, { heard: 'Fix', ok: false },
];

export function createMockTransport({ assistantName = 'Thyx', demo = true, announceAfterMs = 30000 } = {}) {
  const ctx = new AudioContext();
  const messageFns = [];
  const statusFns = [];
  let timers = [];
  let micEnabled = true;
  let phase = 'idle';
  let downAt = 0;
  let pttTimer = null;

  // "Voz" dele: dente de serra filtrado, com sílabas no ganho.
  const remoteDest = ctx.createMediaStreamDestination();
  const botGain = ctx.createGain(); botGain.gain.value = 0;
  const botFilter = ctx.createBiquadFilter(); botFilter.type = 'lowpass'; botFilter.frequency.value = 1400;
  for (const [type, f] of [['sawtooth', 130], ['sine', 260], ['triangle', 900]]) {
    const o = ctx.createOscillator(); o.type = type; o.frequency.value = f; o.connect(botFilter); o.start();
  }
  botFilter.connect(botGain).connect(remoteDest);

  // "Microfone" simulado: o usuário falando enquanto segura a tecla.
  const localDest = ctx.createMediaStreamDestination();
  const micGain = ctx.createGain(); micGain.gain.value = 0;
  const micFilter = ctx.createBiquadFilter(); micFilter.type = 'bandpass'; micFilter.frequency.value = 700; micFilter.Q.value = 0.8;
  for (const [type, f] of [['sawtooth', 190], ['square', 380]]) {
    const o = ctx.createOscillator(); o.type = type; o.frequency.value = f; o.connect(micFilter); o.start();
  }
  micFilter.connect(micGain).connect(localDest);

  function syllables(gain, seconds, peak) {
    const now = ctx.currentTime;
    gain.gain.cancelScheduledValues(now);
    gain.gain.setValueAtTime(0, now);
    let t = now;
    while (t < now + seconds) {
      const len = 0.12 + Math.random() * 0.16;
      gain.gain.setTargetAtTime(peak * (0.5 + Math.random() * 0.5), t, 0.03);
      gain.gain.setTargetAtTime(0.02, t + len, 0.04);
      t += len + (Math.random() < 0.15 ? 0.35 : 0.06);
    }
    gain.gain.setTargetAtTime(0, now + seconds, 0.05);
  }
  function silence(gain) {
    gain.gain.cancelScheduledValues(ctx.currentTime);
    gain.gain.setTargetAtTime(0, ctx.currentTime, 0.03);
  }

  const emit = (msg) => messageFns.forEach((fn) => fn(msg));
  noticeListeners.push((count) => emit({ type: 'waiting', count }));
  const status = (s) => statusFns.forEach((fn) => fn(s));
  const at = (ms, fn) => timers.push(setTimeout(fn, ms));
  const clearTimers = () => { timers.forEach(clearTimeout); timers = []; };

  function setPhase(p) { phase = p; emit({ type: 'state', state: p }); }

  // ---- nome de chamada simulado ----
  let wakeOn = true;
  let muted = false;
  let calibrated = false;
  let calibrationTimers = [];
  const emitWake = (state) => emit({
    type: 'wake', enabled: wakeOn, name: assistantName, calibrated,
    state: !wakeOn || muted ? 'off' : (state || 'waiting'),
  });
  const calibrationMsg = (status, step, extra = {}) => emit({
    type: 'calibration', status, step, total: 5, heard: null, ok: null,
    recognized_before: null, recognized_after: null, variants: null, text: null, ...extra,
  });
  function stopCalibration() { calibrationTimers.forEach(clearTimeout); calibrationTimers = []; }
  function startCalibration() {
    stopCalibration();
    CALIBRATION_STEPS.forEach((sample, i) => {
      const step = i + 1;
      calibrationTimers.push(setTimeout(() => calibrationMsg('listening', step), i * 1700));
      calibrationTimers.push(setTimeout(() => calibrationMsg('heard', step, sample), i * 1700 + 900));
    });
    calibrationTimers.push(setTimeout(() => {
      calibrated = true;
      calibrationMsg('done', 5, {
        recognized_before: 2, recognized_after: 5, variants: ['Tics', 'Thix'],
        text: 'Agora reconheço 5 de 5. Aprendi duas grafias: Tics e Thix.',
      });
      emitWake();
    }, 5 * 1700));
  }
  function simulateAnnouncement() {
    emit({
      type: 'announcement', id: 101, kind: 'reminder', title: 'Beber água',
      text: 'Lembrete: hora de beber água.', panel: null, spoken: true, missed: false,
    });
  }
  function listen() { setPhase('listening'); if (micEnabled) syllables(micGain, 30, 0.1); }
  function speak(msg, seconds, after = 0) {
    at(after, () => emit(msg));
    at(after + 150, () => { setPhase('speaking'); syllables(botGain, seconds, 0.12); });
    at(after + 150 + seconds * 1000, () => { silence(botGain); setPhase('idle'); });
  }

  function runDemo() {
    at(100, () => emitWake('hearing')); // the name being checked, as the real server would show it
    at(290, () => emitWake('waiting'));
    at(300, listen);
    at(1300, () => { silence(micGain); emit({ type: 'transcript', text: 'compara três fontes de 5 V' }); setPhase('thinking'); });
    speak(reply('Separei três opções. A melhor para os servos é a de 3 ampères; os detalhes estão no painel.', {
      project: 'Eletrônica', panel: DEMO_PANEL, sources: DEMO_SOURCES,
    }), 4, 2000);
    at(7000, listen);
    at(8000, () => { silence(micGain); emit({ type: 'transcript', text: 'guarda que eu escolhi a fonte B' }); setPhase('thinking'); });
    speak(reply('Posso guardar isso na memória do projeto?', {
      project: 'Eletrônica',
      pending: { id: 'demo-1', description: 'Guardar na memória: a fonte escolhida para a bancada é a Fonte B (3 A).' },
    }), 2.5, 8800);
    at(12500, listen);
    at(13500, () => { silence(micGain); emit({ type: 'transcript', text: 'dá uma olhada na bancada' }); setPhase('thinking'); });
    speak(reply('Preciso ver a bancada. Posso tirar uma foto?', { project: 'Eletrônica', needs_photo: true }), 2.5, 14300);
  }

  function onPtt(state) {
    if (state === 'down') {
      if (phase === 'thinking') { emit({ type: 'notice', level: 'info', text: 'Um instante, ainda estou pensando.' }); return; }
      downAt = performance.now();
      clearTimeout(pttTimer);
      pttTimer = setTimeout(() => {
        clearTimers(); silence(botGain); listen();
      }, 250);
      return;
    }
    clearTimeout(pttTimer);
    if (phase !== 'listening' || performance.now() - downAt < 250) return;
    at(350, () => {
      silence(micGain);
      emit({ type: 'transcript', text: 'isto é um teste da tela' });
      setPhase('thinking');
    });
    speak(reply('Ouvi você. Esta é uma resposta simulada, sem servidor.'), 2.5, 1300);
  }

  return {
    localStream: localDest.stream,
    remoteStream: remoteDest.stream,
    onMessage(fn) { messageFns.push(fn); },
    onStatus(fn) { statusFns.push(fn); },
    async connect() {
      if (ctx.state === 'suspended') await ctx.resume();
      status('connecting');
      setTimeout(() => {
        status('connected');
        emit({ type: 'hello', version: 2, assistant: assistantName, project: null });
        setPhase('idle');
        emitWake();
        emit({ type: 'waiting', count: mockNotices.filter((n) => n.status === 'waiting').length });
        setTimeout(simulateAnnouncement, announceAfterMs); // not tied to the demo's timers: a key press must not cancel it
        if (demo) runDemo();
      }, 150);
    },
    send(message) {
      if (!message || typeof message !== 'object') return;
      if (message.type === 'mute') { muted = message.muted === true; if (muted) stopCalibration(); emitWake(); }
      else if (message.type === 'wake') { wakeOn = message.enabled === true; emitWake(); }
      else if (message.type === 'calibrate') {
        if (message.action === 'start' && wakeOn && !muted) startCalibration();
        else if (message.action === 'cancel') { stopCalibration(); calibrationMsg('cancelled', 0); }
      } else if (message.type === 'ptt') onPtt(message.state);
      else if (message.type === 'stop') { clearTimers(); silence(botGain); setPhase('idle'); }
      else if (message.type === 'confirm') {
        emit({ type: 'notice', level: 'info', text: message.accept ? 'Pronto, guardei.' : 'Tudo bem, não guardei.' });
      }
    },
    async sendPhoto(_bytes, _text) {
      setPhase('thinking');
      speak(reply('Vi a bancada: a fonte está ligada e os três servos estão conectados.'), 3, 1200);
      return { ok: true, status: 202 };
    },
    setMicEnabled(on) { micEnabled = Boolean(on); if (!micEnabled) silence(micGain); },
    close() { clearTimers(); status('disconnected'); ctx.close(); },
  };
}
