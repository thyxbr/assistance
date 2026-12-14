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

/** Dados de exemplo no lugar do cérebro (só no modo simulado). */
export async function mockBrainGet(path, params = {}) {
  if (path === '/projects') return MOCK_PROJECTS;
  if (path === '/usage') return { month_usd: 1.23, limit_usd: 20 };
  if (path === '/facts') {
    const q = String(params.q || '').toLowerCase();
    return MOCK_FACTS.filter((f) => !q || `${f.text} ${f.project}`.toLowerCase().includes(q));
  }
  throw new Error('caminho não permitido');
}

function reply(text, extra = {}) {
  return {
    type: 'reply', text, project: null, panel: null, sources: [], pending: null,
    needs_photo: false, warning: null, ...extra,
  };
}

export function createMockTransport({ assistantName = 'Assistente', demo = true } = {}) {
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
  const status = (s) => statusFns.forEach((fn) => fn(s));
  const at = (ms, fn) => timers.push(setTimeout(fn, ms));
  const clearTimers = () => { timers.forEach(clearTimeout); timers = []; };

  function setPhase(p) { phase = p; emit({ type: 'state', state: p }); }
  function listen() { setPhase('listening'); if (micEnabled) syllables(micGain, 30, 0.1); }
  function speak(msg, seconds, after = 0) {
    at(after, () => emit(msg));
    at(after + 150, () => { setPhase('speaking'); syllables(botGain, seconds, 0.12); });
    at(after + 150 + seconds * 1000, () => { silence(botGain); setPhase('idle'); });
  }

  function runDemo() {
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
        emit({ type: 'hello', version: 1, assistant: assistantName, project: null });
        setPhase('idle');
        if (demo) runDemo();
      }, 150);
    },
    send(message) {
      if (!message || typeof message !== 'object') return;
      if (message.type === 'ptt') onPtt(message.state);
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
