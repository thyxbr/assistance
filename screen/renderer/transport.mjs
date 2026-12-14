// Cliente WebRTC do servidor de voz (contrato da etapa 2, protocolo versão 1).
// - microfone com cancelamento de eco, supressão de ruído e ganho automático, pedido ANTES da oferta;
// - a faixa do microfone entra primeiro (linha de mídia 0); canal de dados 'assistente' criado aqui;
// - sem STUN/TURN; espera a coleta ICE terminar (até 3 s) e manda a oferta completa;
// - 'ping' a cada segundo; nova tentativa a cada 2 s se cair.
//
// Interface (igual à do mock-transport.mjs): connect(), send(message), onMessage(fn),
// onStatus(fn), localStream, remoteStream, setMicEnabled(on), sendPhoto(bytes, text), close().
// onStatus recebe 'connecting' | 'connected' | 'track' | 'disconnected' | 'error' e um detalhe.

const RECONNECT_MS = 2000;
const PING_MS = 1000;
const ICE_WAIT_MS = 3000;

function waitForIce(pc, capMs) {
  if (pc.iceGatheringState === 'complete') return Promise.resolve();
  return new Promise((resolve) => {
    const done = () => { clearTimeout(timer); pc.removeEventListener('icegatheringstatechange', check); resolve(); };
    const check = () => { if (pc.iceGatheringState === 'complete') done(); };
    const timer = setTimeout(done, capMs);
    pc.addEventListener('icegatheringstatechange', check);
  });
}

export function createTransport({ api, log = () => {} }) {
  const messageFns = [];
  const statusFns = [];
  let pc = null;
  let dc = null;
  let pingTimer = null;
  let retryTimer = null;
  let attempt = 0;
  let closed = false;
  let micEnabled = true;
  let everConnected = false;

  const self = {
    localStream: null,
    remoteStream: new MediaStream(),
    onMessage(fn) { messageFns.push(fn); },
    onStatus(fn) { statusFns.push(fn); },
    connect,
    send,
    setMicEnabled,
    sendPhoto: (bytes, text) => api.sendPhoto(bytes, text),
    close,
  };

  const status = (s, detail) => statusFns.forEach((fn) => fn(s, detail));
  const emit = (m) => messageFns.forEach((fn) => fn(m));

  async function getMic() {
    const live = self.localStream && self.localStream.getAudioTracks().some((t) => t.readyState === 'live');
    if (live) return;
    self.localStream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      video: false,
    });
    for (const t of self.localStream.getAudioTracks()) t.enabled = micEnabled;
  }

  function teardown() {
    clearInterval(pingTimer); pingTimer = null;
    if (dc) { dc.onopen = dc.onclose = dc.onmessage = null; try { dc.close(); } catch { /* closed */ } }
    if (pc) { pc.ontrack = pc.onconnectionstatechange = null; try { pc.close(); } catch { /* closed */ } }
    dc = null; pc = null;
  }

  function fail(id, reason) {
    if (id !== attempt || closed) return;
    attempt += 1; // ignora eventos atrasados desta tentativa
    teardown();
    log(`conexão perdida: ${reason}`);
    status('disconnected', reason);
    clearTimeout(retryTimer);
    retryTimer = setTimeout(connect, RECONNECT_MS);
  }

  async function connect() {
    if (closed) return;
    clearTimeout(retryTimer);
    teardown();
    const id = ++attempt;
    status('connecting');
    try {
      await getMic();
    } catch (err) {
      log(`microfone indisponível: ${err && err.name}`);
      status('error', 'Não consegui abrir o microfone. Confira se ele está ligado e liberado.');
      if (id === attempt) { attempt += 1; retryTimer = setTimeout(connect, RECONNECT_MS); }
      return;
    }
    if (id !== attempt || closed) return;
    try {
      pc = new RTCPeerConnection({ iceServers: [] });
      const mic = self.localStream.getAudioTracks()[0];
      pc.addTrack(mic, self.localStream); // primeiro: linha de mídia 0
      dc = pc.createDataChannel('assistente', { ordered: true });
      dc.onopen = () => {
        if (id !== attempt) return;
        everConnected = true;
        log('conectado');
        status('connected');
        clearInterval(pingTimer);
        pingTimer = setInterval(() => { if (dc && dc.readyState === 'open') dc.send('ping'); }, PING_MS);
      };
      dc.onclose = () => fail(id, 'canal de dados fechado');
      dc.onmessage = (e) => {
        if (typeof e.data !== 'string') return;
        let msg;
        try { msg = JSON.parse(e.data); } catch { return; }
        if (msg && typeof msg === 'object' && typeof msg.type === 'string') emit(msg);
      };
      pc.ontrack = (e) => {
        if (e.track.kind !== 'audio') return;
        self.remoteStream = new MediaStream([e.track]);
        status('track');
      };
      pc.onconnectionstatechange = () => {
        const s = pc && pc.connectionState;
        if (s === 'failed' || s === 'disconnected' || s === 'closed') fail(id, `conexão ${s}`);
      };
      await pc.setLocalDescription(await pc.createOffer());
      const iceStart = performance.now();
      await waitForIce(pc, ICE_WAIT_MS);
      if (id !== attempt || !pc) return;
      if (!everConnected) log(`ICE ${pc.iceGatheringState} em ${Math.round(performance.now() - iceStart)} ms`);
      const answer = await api.offer({ sdp: pc.localDescription.sdp, type: 'offer' });
      if (id !== attempt || !pc) return;
      await pc.setRemoteDescription({ sdp: answer.sdp, type: answer.type || 'answer' });
    } catch (err) {
      const why = String((err && err.message) || err).replace(/^Error invoking remote method '[^']+': (Error: )?/, '');
      if (!everConnected) log(`falha ao conectar: ${why}`);
      fail(id, why);
    }
  }

  function send(message) {
    if (!dc || dc.readyState !== 'open') return false;
    dc.send(JSON.stringify(message));
    return true;
  }

  function setMicEnabled(on) {
    micEnabled = Boolean(on);
    if (self.localStream) for (const t of self.localStream.getAudioTracks()) t.enabled = micEnabled;
  }

  function close() {
    closed = true;
    attempt += 1;
    clearTimeout(retryTimer);
    teardown();
    if (self.localStream) for (const t of self.localStream.getTracks()) t.stop();
    status('disconnected', 'fechado');
  }

  return self;
}
