// Tela do assistente: junta a esfera, o áudio e o transporte.
import { createOrb, PHASE_COLORS } from './orb.mjs';
import { createAudioMeter } from './audio.mjs';
import { createMockTransport } from './mock-transport.mjs';

const $ = (id) => document.getElementById(id);
const api = window.assistente;

const WORDS = {
  offline: ['conectando', 'Conectando ao assistente...'],
  idle: ['em repouso', 'Segure a barra de espaço para falar.'],
  listening: ['ouvindo', 'Estou ouvindo.'],
  thinking: ['pensando', 'Um instante.'],
  speaking: ['falando', ''],
  muted: ['com microfone desligado', 'Microfone desligado.'],
};

let phase = 'offline';
let muted = false;
let lastTranscript = '';
let lastReply = '';

function render(caption) {
  const shown = muted ? 'muted' : phase;
  $('st').textContent = WORDS[shown][0];
  $('cap').textContent = caption ?? WORDS[shown][1];
  document.documentElement.style.setProperty('--now', `rgb(${PHASE_COLORS[shown]})`);
}

const meter = createAudioMeter();
createOrb($('orb'), {
  getPhase: () => (muted ? 'muted' : phase),
  getLevels: (p) => meter.currentLevels(p),
  isPanelOpen: () => $('app').classList.contains('open'),
});

const config = await api.config();
$('name').textContent = config.assistantName;
document.title = config.assistantName;
$('note').hidden = !config.mock;
render();

const transport = config.mock ? createMockTransport({ assistantName: config.assistantName }) : null;

function onMessage(msg) {
  if (!msg || typeof msg.type !== 'string') return;
  if (msg.type === 'state' && WORDS[msg.state]) {
    phase = msg.state;
    if (phase === 'thinking' && lastTranscript) render(`“${lastTranscript}”`);
    else if (phase === 'speaking') render(lastReply);
    else render();
  } else if (msg.type === 'transcript') {
    lastTranscript = String(msg.text || '');
  } else if (msg.type === 'reply') {
    lastReply = String(msg.text || '');
    if (msg.project !== undefined) $('pj').textContent = msg.project ? `Projeto ${msg.project}` : 'Conversa geral';
    render(lastReply);
  } else if (msg.type === 'notice') {
    $('cap').textContent = String(msg.text || '');
  }
}

if (transport) {
  transport.onMessage(onMessage);
  transport.onStatus((s) => { if (s === 'disconnected') { phase = 'offline'; render(); } });
  meter.setMicStream(transport.localStream);
  meter.setRemoteStream(transport.remoteStream);
  $('voice').srcObject = transport.remoteStream;
  await meter.resume();
  await transport.connect();
}

$('mic').onclick = () => {
  muted = !muted;
  $('mic').setAttribute('aria-pressed', String(muted));
  $('cut').toggleAttribute('hidden', !muted);
  transport?.setMicEnabled(!muted);
  render();
};
