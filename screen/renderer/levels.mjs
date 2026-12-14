// Pure audio-level math (no DOM): used by audio.mjs and tested with node --test.

/** Root mean square of time-domain samples in -1..1. */
export function rms(samples) {
  if (!samples || samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}

/** Average of byte frequency data (0..255) split into `count` equal ranges, each 0..1. */
export function bands(frequencyData, count = 3) {
  const out = new Array(count).fill(0);
  const n = frequencyData ? frequencyData.length : 0;
  if (n === 0) return out;
  for (let b = 0; b < count; b++) {
    const start = Math.floor((b * n) / count);
    const end = Math.max(start + 1, Math.floor(((b + 1) * n) / count));
    let sum = 0;
    for (let i = start; i < end && i < n; i++) sum += frequencyData[i];
    out[b] = sum / ((end - start) * 255);
  }
  return out;
}

/** Exponential smoothing: move `factor` of the way from previous to next. */
export function smooth(previous, next, factor) {
  return previous + (next - previous) * factor;
}

/** Map an RMS value to a 0..1 orb level; normal speech (0.02-0.2) fills most of the range. */
export function toLevel(value, gain = 6) {
  if (!(value > 0)) return 0;
  return Math.min(1, Math.sqrt(value * gain));
}
