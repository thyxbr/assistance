// Texto do painel "Nome de chamada" e da calibração. Puro: sem DOM, testado com node --test.
// A calibração que chega aqui já passou por protocol.mjs (campos limpos, em camelCase).

export const INTRO = 'Fale só o nome, 5 vezes, com uma pausa entre elas.';

const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const clamp01 = (n) => Math.min(1, Math.max(0, n));
const text = (v, max = 500) => (typeof v === 'string' ? v.slice(0, max) : '');

/** {title, lines, progress (0..1), canCancel, done} for a calibration state (or null). */
export function calibrationView(calibration) {
  const c = isObj(calibration) ? calibration : null;
  if (!c) return { title: 'Calibrar o nome', lines: [INTRO], progress: 0, canCancel: false, done: false };

  const total = Number.isInteger(c.total) && c.total > 0 ? c.total : 5;
  const step = Math.min(total, Math.max(1, Number.isInteger(c.step) ? c.step : 1));
  const serverText = text(c.text);

  switch (c.status) {
    case 'listening':
      return {
        title: `${step} de ${total}`,
        lines: [INTRO, `Estou ouvindo a vez ${step}. Fale o nome.`],
        progress: clamp01((step - 1) / total),
        canCancel: true,
        done: false,
      };
    case 'heard': {
      const heard = text(c.heard, 100).trim();
      const lines = [heard ? `O Whisper escreveu: “${heard}”.` : 'Não entendi nada desta vez.'];
      if (heard) lines.push(c.ok === true ? 'Reconheci como o nome.' : 'Não reconheci como o nome ainda.');
      return { title: `${step} de ${total}`, lines, progress: clamp01(step / total), canCancel: true, done: false };
    }
    case 'done': {
      const lines = [];
      const before = Number.isInteger(c.recognizedBefore) ? c.recognizedBefore : null;
      const after = Number.isInteger(c.recognizedAfter) ? c.recognizedAfter : null;
      if (serverText) lines.push(serverText);
      else if (before !== null && after !== null) lines.push(`Antes eu reconhecia ${before} de ${total}. Agora reconheço ${after} de ${total}.`);
      else lines.push('Calibração concluída.');
      const learned = Array.isArray(c.variants) ? c.variants.filter((v) => typeof v === 'string' && v) : [];
      if (learned.length) lines.push(`Grafias aprendidas: ${learned.join(', ')}.`);
      return { title: 'Calibração pronta', lines, progress: 1, canCancel: false, done: true };
    }
    case 'cancelled':
      return { title: 'Calibração cancelada', lines: ['Nada foi mudado.'], progress: 0, canCancel: false, done: true };
    case 'error':
      return {
        title: 'A calibração não funcionou',
        lines: [serverText || 'Tente de novo daqui a pouco.'],
        progress: 0,
        canCancel: false,
        done: true,
      };
    default:
      return { title: 'Calibrar o nome', lines: [INTRO], progress: 0, canCancel: false, done: false };
  }
}

/**
 * What the "Nome de chamada" panel shows when no calibration is running.
 * wake = state.wake; ctx = {muted, connected, version}.
 * -> {name, status, toggleLabel, canToggle, canCalibrate, notes, learned, calibratedLine}
 */
export function wakePanelInfo(wake, ctx) {
  const w = isObj(wake) ? wake : {};
  const c = isObj(ctx) ? ctx : {};
  const name = text(w.name, 40) || 'Thyx';
  const enabled = w.enabled === true;
  const connected = c.connected === true;
  const supported = (Number.isInteger(c.version) ? c.version : 1) >= 2;
  const notes = [];
  if (!connected) notes.push('Sem conexão com o assistente agora.');
  else if (!supported) notes.push('O servidor de voz que está ligado ainda não conhece o nome de chamada. Feche e abra o assistente-tela de novo.');
  if (c.muted === true) notes.push('O microfone está desligado (Mudo). Enquanto estiver, eu não escuto nada, nem o nome.');
  else if (enabled && w.state === 'off' && connected && supported) notes.push('O reconhecimento de voz não está disponível agora, então não consigo ouvir o nome.');
  const usable = connected && supported;
  return {
    name,
    status: enabled ? `O nome está ligado. Diga “${name}” para me chamar.` : 'O nome está desligado. Só a barra de espaço me chama.',
    toggleLabel: enabled ? 'Desligar' : 'Ligar',
    canToggle: usable,
    canCalibrate: usable && c.muted !== true && enabled && w.state !== 'off',
    notes,
    learned: Array.isArray(w.learned) ? w.learned.filter((v) => typeof v === 'string' && v).slice(0, 20) : [],
    calibratedLine: w.calibrated === true ? 'Já calibrado. Pode calibrar de novo quando quiser.' : 'Ainda não calibrado.',
  };
}
