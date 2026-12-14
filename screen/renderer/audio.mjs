// Mede o volume e as faixas de frequência do microfone e da voz do assistente.
// Os analisadores NUNCA vão para a saída de som (a voz já toca pelo <audio>).
import { rms, bands, smooth, toLevel } from './levels.mjs';

const VOICE_MAX_HZ = 4000; // a energia da fala fica quase toda abaixo disso
const VOICE_MIN_HZ = 80;

function makeAnalyser(ctx) {
  const a = ctx.createAnalyser();
  a.fftSize = 1024;
  a.smoothingTimeConstant = 0.6;
  a.minDecibels = -90;
  a.maxDecibels = -25;
  return { analyser: a, time: new Float32Array(a.fftSize), freq: new Uint8Array(a.frequencyBinCount), source: null, stream: null };
}

export function createAudioMeter() {
  const ctx = new AudioContext();
  const mic = makeAnalyser(ctx);
  const remote = makeAnalyser(ctx);
  const binHz = ctx.sampleRate / mic.analyser.fftSize;
  const lo = Math.max(1, Math.floor(VOICE_MIN_HZ / binHz));
  const hi = Math.ceil(VOICE_MAX_HZ / binHz);
  let last = { amp: 0, bands: [0, 0, 0] };

  function attach(slot, stream) {
    if (slot.stream === stream && slot.source) return;
    if (slot.source) { try { slot.source.disconnect(); } catch { /* already gone */ } }
    slot.source = null;
    slot.stream = stream || null;
    if (!stream || stream.getAudioTracks().length === 0) return;
    try {
      slot.source = ctx.createMediaStreamSource(stream);
      slot.source.connect(slot.analyser); // só o analisador: nada vai para ctx.destination
    } catch {
      slot.source = null;
    }
  }

  function read(slot) {
    if (!slot.source) return { amp: 0, bands: [0, 0, 0] };
    slot.analyser.getFloatTimeDomainData(slot.time);
    slot.analyser.getByteFrequencyData(slot.freq);
    return { amp: toLevel(rms(slot.time)), bands: bands(slot.freq.subarray(lo, hi), 3) };
  }

  return {
    setMicStream: (stream) => attach(mic, stream),
    setRemoteStream: (stream) => attach(remote, stream),
    resume: () => (ctx.state === 'suspended' ? ctx.resume() : Promise.resolve()),
    /** {amp, bands}: microfone em 'listening', voz dele em 'speaking', silêncio no resto. */
    currentLevels(phase) {
      let now = { amp: 0, bands: [0, 0, 0] };
      if (phase === 'listening' || phase === 'hearing') now = read(mic); // local analysis only, never sent anywhere
      else if (phase === 'speaking') now = read(remote);
      last = { amp: now.amp, bands: last.bands.map((b, i) => smooth(b, now.bands[i], 0.35)) };
      return last;
    },
  };
}
