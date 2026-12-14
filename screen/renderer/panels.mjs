// Painel lateral: detalhes da resposta, fontes, pedido pendente, pedido de foto,
// e os botões laterais (Projetos, Memórias, Câmera e os que chegam em outras etapas).
// Todo texto vindo do servidor, do modelo, da web ou da memória entra por textContent.
import { parse } from './markdown.mjs';
import { openCamera, captureFrame, takePhoto, stopStream } from './camera.mjs';

const LATER = {
  con: ['Conversas', 'A lista de conversas antigas chega em breve. Por enquanto, o que importa de cada conversa fica guardado na memória.'],
  eqp: ['Tarefas', 'As tarefas feitas pela equipe interna do assistente chegam na etapa 7.'],
  rot: ['Rotinas', 'Rotinas e lembretes chegam na etapa 4.'],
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
export function createPanels({ app, dispatch, getState, transport, brainGet, openExternal, log = () => {} }) {
  const $ = (id) => document.getElementById(id);
  const pane = $('pane');
  const title = $('pt');
  const body = $('body');
  let view = null;
  let camStream = null;
  let photo = null; // {url, status} da última foto pedida pelo assistente
  let projectSeen = null;
  let searchSeq = 0;

  const notify = (text, level = 'error') => dispatch({ type: 'notice', level, text });
  const openLink = (url) => { openExternal(url).catch(() => notify('Não consegui abrir o link.')); };

  function setView(next) {
    if (view === 'cam' && next !== 'cam') { stopStream(camStream); camStream = null; }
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
    if (s.warning) parts.push(el('p', { class: 'card muted', text: s.warning }));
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
      } else if (view === 'reply' && (next.pending !== prev.pending || next.needsPhoto !== prev.needsPhoto || next.warning !== prev.warning)) {
        render();
      }
    },
  };
}
