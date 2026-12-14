// Painel lateral: detalhes da resposta, fontes, pedido pendente, pedido de foto,
// e os botões laterais (Projetos, Memórias, Câmera e os que chegam em outras etapas).
// Todo texto vindo do servidor, do modelo, da web ou da memória entra por textContent.
import { parse } from './markdown.mjs';
import { openCamera, captureFrame, takePhoto, stopStream } from './camera.mjs';
import { routineRow, noticeRow, statusLine, limitNotice } from './routines.mjs';
import { calibrationView, wakePanelInfo } from './wake.mjs';

const ROUTINES_REFRESH_MS = 30000;
const ACTION_LABELS = { pause: 'Pausar', resume: 'Retomar', cancel: 'Cancelar' };
const ROUTINES_HELP = 'Nenhuma rotina ainda. Diga, por exemplo: “me lembra de treinar às 19:30”.';

const LATER = {
  con: ['Conversas', 'A lista de conversas antigas chega em breve. Por enquanto, o que importa de cada conversa fica guardado na memória.'],
  eqp: ['Tarefas', 'As tarefas feitas pela equipe interna do assistente chegam na etapa 7.'],
  nav: ['Navegador do assistente', 'O navegador próprio do assistente chega na etapa 5.'],
};
const BRAIN_DOWN = 'Não consegui falar com o cérebro. Ele está ligado?';

/** el('p', {class, text, attrs, on}, ...children) */
function el(tag, opts = {}, ...children) {
  const node = document.createElement(tag);
  if (opts.class) node.className = opts.class;
  if (opts.text !== undefined) node.textContent = String(opts.text);
  for (const [k, v] of Object.entries(opts.attrs || {})) node.setAttribute(k, String(v));
  for (const [k, fn] of Object.entries(opts.on || {})) node.addEventListener(k, fn);
  for (const c of children) if (c) node.append(c);
  return node;
}

function renderSpans(spans, openLink) {
  const frag = document.createDocumentFragment();
  for (const s of spans) {
    let node = document.createTextNode(s.text);
    if (s.code) node = el('code', {}, node);
    if (s.italic) node = el('em', {}, node);
    if (s.bold) node = el('strong', {}, node);
    if (s.href) {
      node = el('button', { class: 'link', attrs: { type: 'button', title: s.href }, on: { click: () => openLink(s.href) } }, node);
    }
    frag.append(node);
  }
  return frag;
}

export function renderMarkdown(markdown, openLink) {
  const root = el('div', { class: 'md' });
  for (const b of parse(markdown)) {
    if (b.type === 'heading') root.append(el(b.level <= 2 ? 'h3' : 'h4', {}, renderSpans(b.spans, openLink)));
    else if (b.type === 'paragraph') root.append(el('p', {}, renderSpans(b.spans, openLink)));
    else if (b.type === 'list') root.append(el(b.ordered ? 'ol' : 'ul', {}, ...b.items.map((it) => el('li', {}, renderSpans(it, openLink)))));
    else if (b.type === 'code') root.append(el('pre', {}, el('code', { text: b.text })));
    else if (b.type === 'rule') root.append(el('hr'));
    else if (b.type === 'table') {
      const head = el('thead', {}, el('tr', {}, ...b.header.map((c) => el('th', {}, renderSpans(c, openLink)))));
      const body = el('tbody', {}, ...b.rows.map((r) => el('tr', {}, ...r.map((c) => el('td', {}, renderSpans(c, openLink))))));
      root.append(el('table', {}, head, body));
    }
  }
  return root;
}

/**
 * createPanels({ app, dispatch, getState, transport, brainGet, openExternal, log })
 * Retorna { isOpen(), close(), onState(prev, next) }.
 */
export function createPanels({ app, dispatch, getState, transport, brainGet, brainPost, openExternal, log = () => {} }) {
  const $ = (id) => document.getElementById(id);
  const pane = $('pane');
  const title = $('pt');
  const body = $('body');
  let view = null;
  let camStream = null;
  let photo = null; // {url, status} da última foto pedida pelo assistente
  let projectSeen = null;
  let searchSeq = 0;
  let routinesSeq = 0;
  let routinesTimer = null;
  let routinesLoaded = false; // false on open: show "Carregando..."; true on reloads: no flicker

  const notify = (text, level = 'error') => dispatch({ type: 'notice', level, text });
  const openLink = (url) => { openExternal(url).catch(() => notify('Não consegui abrir o link.')); };

  function setView(next) {
    if (view === 'cam' && next !== 'cam') { stopStream(camStream); camStream = null; }
    if (view === 'rot' && next !== 'rot') { clearInterval(routinesTimer); routinesTimer = null; routinesLoaded = false; }
    if (view === 'wak' && next !== 'wak') endCalibration();
    view = next;
    app.classList.toggle('open', Boolean(view));
    pane.setAttribute('aria-hidden', String(!view));
    for (const b of document.querySelectorAll('[data-p]')) b.setAttribute('aria-pressed', String(b.dataset.p === view));
    if (!view) { body.replaceChildren(); title.textContent = ''; return; }
    body.scrollTop = 0;
    render();
  }

  function show(titleText, ...children) {
    title.textContent = titleText;
    body.replaceChildren(...children.filter(Boolean));
  }

  async function sendPhoto(bytes, text) {
    dispatch({ type: 'photo-sent' });
    try {
      const r = await transport.sendPhoto(bytes, text);
      if (r && r.ok) return true;
      const status = r && r.status;
      notify(status === 409 ? 'O assistente não está conectado.' : status === 415 ? 'A foto precisa ser JPEG.' : 'Não consegui enviar a foto.');
    } catch {
      notify('Não consegui enviar a foto.');
    }
    return false;
  }

  // ---- resposta ----
  function replyView() {
    const s = getState();
    const parts = [];
    if (s.pending) {
      const { id, description } = s.pending;
      const answer = (accept) => {
        transport.send({ type: 'confirm', id, accept });
        dispatch({ type: 'pending-answered' });
      };
      parts.push(el('div', { class: 'card' },
        el('p', { text: description }),
        el('div', { class: 'acts' },
          el('button', { class: 'main', text: 'Confirmar', attrs: { type: 'button' }, on: { click: () => answer(true) } }),
          el('button', { text: 'Cancelar', attrs: { type: 'button' }, on: { click: () => answer(false) } }))));
    }
    if (s.needsPhoto) {
      parts.push(el('div', { class: 'card' },
        el('p', { text: 'Posso tirar uma foto?' }),
        el('div', { class: 'acts' },
          el('button', { class: 'main', text: 'Sim', attrs: { type: 'button' }, on: { click: acceptPhoto } }),
          el('button', { text: 'Não', attrs: { type: 'button' }, on: { click: () => { dispatch({ type: 'photo-answered' }); notify('Tudo bem, sem foto.', 'info'); } } }))));
    }
    if (photo) {
      parts.push(el('p', { class: 'muted', text: photo.status }));
      if (photo.url) parts.push(el('img', { class: 'vid', attrs: { src: photo.url, alt: 'Foto tirada pela câmera' } }));
    }
    if (s.panel) parts.push(renderMarkdown(s.panel.markdown, openLink));
    if (s.sources.length) {
      parts.push(el('h3', { text: 'Fontes' }));
      for (const src of s.sources) {
        parts.push(el('button', { class: 'src link', attrs: { type: 'button', title: src.url }, on: { click: () => openLink(src.url) } },
          document.createTextNode(src.title), el('small', { text: src.url })));
      }
    }
    show((s.panel && s.panel.title) || 'Resposta', ...parts);
  }

  async function acceptPhoto() {
    dispatch({ type: 'photo-answered' });
    photo = { url: null, status: 'Tirando a foto...' };
    if (view === 'reply') render();
    try {
      const shot = await takePhoto();
      photo = { url: shot.url, status: 'Foto enviada. Ele está olhando.' };
      if (view === 'reply') render();
      if (!(await sendPhoto(shot.bytes, 'Aqui está a foto.'))) photo.status = 'A foto não foi enviada.';
    } catch (err) {
      log(`câmera: ${err && err.message}`);
      photo = { url: null, status: 'Não consegui usar a câmera.' };
    }
    if (view === 'reply') render();
  }

  // ---- projetos (só leitura) ----
  async function projectsView() {
    show('Projetos', el('p', { class: 'muted', text: 'Carregando...' }));
    let list;
    try { list = await brainGet('/projects'); } catch { if (view === 'pro') show('Projetos', el('p', { text: BRAIN_DOWN })); return; }
    if (view !== 'pro') return;
    if (!Array.isArray(list)) list = [];
    const seen = projectSeen && list.find((p) => p.id === projectSeen);
    if (seen) {
      show(`Projeto ${seen.name}`,
        el('div', { class: 'acts' }, el('button', { text: 'Todos os projetos', attrs: { type: 'button' }, on: { click: () => { projectSeen = null; render(); } } })),
        el('h3', { text: 'Objetivo' }), el('p', { text: seen.goal || 'Sem objetivo anotado.' }),
        el('h3', { text: 'Onde paramos' }), el('p', { text: seen.last_point || 'Ainda nada anotado.' }),
        el('h3', { text: 'Próximo passo' }), el('p', { text: seen.next_step || 'Ainda nada anotado.' }),
        el('p', { class: 'muted', text: 'Para abrir este projeto na conversa, peça por voz.' }));
      return;
    }
    const items = list.map((p) => el('button', {
      class: 'pick', attrs: { type: 'button' }, on: { click: () => { projectSeen = p.id; render(); } },
    }, el('span', {}, document.createTextNode(String(p.name ?? '')), el('small', { text: p.goal || '' })),
    getState().project === p.name ? el('i', { text: 'Em uso' }) : null));
    show('Projetos', ...items,
      el('p', { class: 'muted', text: items.length ? 'Para começar outro, diga “cria um projeto”.' : 'Nenhum projeto ainda. Para criar, diga “cria um projeto”.' }));
  }

  // ---- memórias (só leitura) ----
  function memoriesView() {
    const input = el('input', { attrs: { id: 'q', type: 'search', 'aria-label': 'Buscar memórias', placeholder: 'Buscar por assunto ou projeto', autocomplete: 'off' } });
    const results = el('div', { attrs: { id: 'ml', 'aria-live': 'polite' } });
    let timer = null;
    const load = async () => {
      const seq = ++searchSeq;
      const q = input.value.trim();
      results.replaceChildren(el('p', { class: 'muted', text: 'Carregando...' }));
      let facts;
      try { facts = await brainGet('/facts', q ? { q } : {}); } catch { if (seq === searchSeq) results.replaceChildren(el('p', { text: BRAIN_DOWN })); return; }
      if (seq !== searchSeq) return;
      const rows = (Array.isArray(facts) ? facts : []).map((f) => el('div', { class: 'row' },
        el('p', {}, document.createTextNode(String(f.text ?? '')), el('small', { text: [f.project, f.date].filter(Boolean).join(' · ') }))));
      results.replaceChildren(...(rows.length ? rows : [el('p', { text: 'Nenhuma memória encontrada.' })]));
    };
    input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(load, 300); });
    show('Memórias', input, results,
      el('p', { class: 'muted', text: 'Só leitura. Para esquecer algo, peça por voz; a confirmação é por clique.' }));
    load();
  }

  // ---- rotinas e "Esperando você" ----
  async function routinesView() {
    if (!routinesLoaded) show('Rotinas', el('p', { class: 'muted', text: 'Carregando...' }));
    if (!routinesTimer) routinesTimer = setInterval(() => { if (view === 'rot') routinesView(); }, ROUTINES_REFRESH_MS);
    const seq = ++routinesSeq;
    let notices, routines, status = null;
    try {
      [notices, routines] = await Promise.all([brainGet('/notices', { status: 'waiting' }), brainGet('/routines')]);
      status = await brainGet('/routines/status').catch(() => null);
    } catch {
      if (view === 'rot' && seq === routinesSeq) show('Rotinas', el('p', { text: BRAIN_DOWN }));
      return;
    }
    if (view !== 'rot' || seq !== routinesSeq) return;
    const now = new Date();
    const act = async (button, path) => {
      button.disabled = true;
      try {
        const r = await brainPost(path);
        if (!r || !r.ok) notify(r && r.status === 404 ? 'Isso não existe mais.' : 'Não consegui fazer isso agora.');
      } catch {
        notify(BRAIN_DOWN);
      }
      if (view === 'rot') routinesView();
    };
    const btn = (label, path, main = false) => {
      const b = el('button', { class: main ? 'main' : '', text: label, attrs: { type: 'button' } });
      b.addEventListener('click', () => act(b, path));
      return b;
    };

    const parts = [];
    const waiting = (Array.isArray(notices) ? notices : []).map((n) => noticeRow(n, now)).filter((n) => n.id !== null && n.text);
    if (waiting.length) {
      parts.push(el('h3', { text: 'Esperando você' }));
      for (const n of waiting) {
        parts.push(el('div', { class: 'row rrow' },
          el('p', {},
            document.createTextNode(n.text),
            el('small', { text: [n.kindLabel, n.title, n.when].filter(Boolean).join(' · ') }),
            n.flag ? el('small', { class: 'flag', text: n.flag }) : null),
          btn('Visto', `/notices/${n.id}/dismiss`)));
      }
      parts.push(el('div', { class: 'acts' }, btn('Marcar tudo como visto', '/notices/dismiss-all')));
    }

    parts.push(el('h3', { text: 'Rotinas e lembretes' }));
    const rows = (Array.isArray(routines) ? routines : []).map((r) => routineRow(r, now)).filter((r) => r.id !== null && r.title);
    if (!rows.length) parts.push(el('p', { class: 'muted', text: ROUTINES_HELP }));
    for (const r of rows) {
      parts.push(el('div', { class: 'row rrow' },
        el('p', {},
          el('strong', { text: r.title }),
          el('small', { text: r.detail }),
          r.next ? el('small', { text: `Próxima: ${r.next}` }) : null,
          r.note ? el('small', { class: r.status === 'paused' ? 'flag' : '', text: r.note }) : null),
        ...r.actions.map((a) => btn(ACTION_LABELS[a], `/routines/${r.id}/${a}`))));
    }

    const line = statusLine(status);
    const limit = limitNotice(status);
    if (line || limit) {
      parts.push(el('div', { class: 'statusline' },
        line ? el('p', { class: 'muted', text: line }) : null,
        limit ? el('p', { class: 'flag', text: limit }) : null));
    }
    const keep = body.scrollTop;
    show('Rotinas', ...parts);
    body.scrollTop = keep;
    routinesLoaded = true;
  }

  // ---- nome de chamada e calibração ----
  /** Closing the panel (or leaving it) stops a calibration in progress and forgets a finished one. */
  function endCalibration() {
    const c = getState().calibration;
    if (!c) return;
    if (calibrationView(c).canCancel) transport.send({ type: 'calibrate', action: 'cancel' });
    dispatch({ type: 'calibration-closed' });
  }

  function wakeView() {
    const s = getState();
    const info = wakePanelInfo(s.wake, { muted: s.muted, connected: s.connected, version: s.serverVersion });
    const parts = [];
    if (s.calibration) {
      const v = calibrationView(s.calibration);
      const acts = [];
      if (v.canCancel) {
        acts.push(el('button', { text: 'Cancelar', attrs: { type: 'button' }, on: { click: () => {
          transport.send({ type: 'calibrate', action: 'cancel' });
          dispatch({ type: 'calibration-closed' });
        } } }));
      }
      if (v.done) acts.push(el('button', { class: 'main', text: 'Fechar', attrs: { type: 'button' }, on: { click: () => dispatch({ type: 'calibration-closed' }) } }));
      parts.push(el('div', { class: 'card', attrs: { 'aria-live': 'polite' } },
        el('h3', { class: 'calt', text: v.title }),
        ...v.lines.map((line) => el('p', { text: line })),
        el('progress', { attrs: { max: 1, value: v.progress, 'aria-label': 'Andamento da calibração' } }),
        el('div', { class: 'acts' }, ...acts)));
      show('Nome de chamada', ...parts);
      return;
    }
    parts.push(el('p', { text: `Para me chamar, diga “${info.name}” e o pedido: “${info.name}, que horas são?”. Ou diga só o nome e, quando a esfera ficar verde, faça a pergunta.` }));
    parts.push(el('p', { class: 'muted', text: 'A barra de espaço continua funcionando. O microfone só escuta aqui no computador; nada do que não começa com o meu nome é enviado ou guardado.' }));
    parts.push(el('p', { text: info.status }));
    for (const note of info.notes) parts.push(el('p', { class: 'flag', text: note }));
    const toggle = el('button', { text: info.toggleLabel, attrs: { type: 'button' }, on: { click: () => transport.send({ type: 'wake', enabled: !getState().wake.enabled }) } });
    toggle.disabled = !info.canToggle;
    const calibrate = el('button', { class: 'main', text: 'Calibrar', attrs: { type: 'button', id: 'calibrate' }, on: { click: () => {
      transport.send({ type: 'calibrate', action: 'start' });
      dispatch({ type: 'calibration', status: 'listening', step: 1, total: 5 });
    } } });
    calibrate.disabled = !info.canCalibrate;
    parts.push(el('div', { class: 'acts' }, toggle, calibrate));
    parts.push(el('p', { class: 'muted', text: info.calibratedLine }));
    if (info.learned.length) {
      parts.push(el('h3', { text: 'Grafias que já aceito' }));
      parts.push(el('p', { text: info.learned.join(', ') }));
    }
    show('Nome de chamada', ...parts);
  }

  // ---- câmera ----
  async function cameraView() {
    const video = el('video', { class: 'vid', attrs: { autoplay: '', muted: '', playsinline: '', 'aria-label': 'Imagem da câmera' } });
    video.muted = true;
    const result = el('div');
    const button = el('button', { class: 'main', text: 'Tirar foto e perguntar', attrs: { type: 'button' } });
    button.addEventListener('click', async () => {
      button.disabled = true;
      try {
        const shot = await captureFrame(video);
        result.replaceChildren(el('img', { class: 'vid', attrs: { src: shot.url, alt: 'Foto tirada pela câmera' } }),
          el('p', { class: 'muted', text: 'Foto enviada. Ele está olhando.' }));
        if (!(await sendPhoto(shot.bytes, 'O que você vê nesta foto?'))) result.lastChild.textContent = 'A foto não foi enviada.';
      } catch (err) {
        log(`câmera: ${err && err.message}`);
        result.replaceChildren(el('p', { text: 'Não consegui tirar a foto.' }));
      }
      button.disabled = false;
    });
    show('Câmera', el('p', { class: 'muted', text: 'A imagem só sai deste computador quando você pede a foto.' }),
      video, el('div', { class: 'acts' }, button), result);
    try {
      const stream = await openCamera();
      if (view !== 'cam') { stopStream(stream); return; }
      stopStream(camStream);
      camStream = stream;
      video.srcObject = stream;
    } catch (err) {
      log(`câmera: ${err && err.name}`);
      if (view === 'cam') show('Câmera', el('p', { text: 'Não consegui abrir a câmera. Confira se ela está ligada e liberada.' }));
    }
  }

  function render() {
    if (view === 'reply') replyView();
    else if (view === 'pro') projectsView();
    else if (view === 'mem') memoriesView();
    else if (view === 'cam') cameraView();
    else if (view === 'rot') routinesView();
    else if (view === 'wak') wakeView();
    else if (LATER[view]) show(LATER[view][0], el('p', { text: LATER[view][1] }));
  }

  function close() {
    if (view === 'reply') dispatch({ type: 'panel-closed' });
    photo = null;
    setView(null);
  }

  for (const b of document.querySelectorAll('[data-p]')) {
    b.addEventListener('click', () => {
      const target = b.dataset.p;
      if (view === target) { close(); return; }
      if (target === 'pro') projectSeen = null;
      setView(target);
    });
  }
  $('close').addEventListener('click', close);

  return {
    isOpen: () => Boolean(view),
    close,
    onState(prev, next) {
      const fresh = next.panelOpen && (!prev.panelOpen || next.panel !== prev.panel || next.sources !== prev.sources
        || (next.pending && next.pending !== prev.pending) || (next.needsPhoto && !prev.needsPhoto));
      if (fresh) {
        if (next.panel !== prev.panel || next.sources !== prev.sources) photo = null;
        setView('reply');
      } else if (view === 'reply' && !next.panelOpen) {
        photo = null;
        setView(null);
      } else if (view === 'wak' && (next.calibration !== prev.calibration || next.wake !== prev.wake || next.muted !== prev.muted
        || next.connected !== prev.connected || next.serverVersion !== prev.serverVersion)) {
        wakeView();
      } else if (view === 'rot' && (next.waitingCount !== prev.waitingCount || next.announcement !== prev.announcement)) {
        routinesView();
      } else if (view === 'reply' && (next.pending !== prev.pending || next.needsPhoto !== prev.needsPhoto)) {
        render();
      }
    },
  };
}
