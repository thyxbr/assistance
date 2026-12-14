'use strict';
// The only bridge between the page and the main process. The page gets
// window.assistente; it never sees the token, Node.js, or Electron itself.

const { contextBridge, ipcRenderer } = require('electron');

function toBytes(data) {
  if (data instanceof Uint8Array) return data;
  if (data instanceof ArrayBuffer) return new Uint8Array(data);
  throw new Error('Foto inválida.');
}

contextBridge.exposeInMainWorld('assistente', {
  config: () => ipcRenderer.invoke('assistente:config'),
  offer: (offer) => ipcRenderer.invoke('assistente:offer', {
    sdp: String(offer && offer.sdp),
    type: String(offer && offer.type),
    pc_id: offer && offer.pc_id ? String(offer.pc_id) : undefined,
    restart_pc: Boolean(offer && offer.restart_pc),
  }),
  sendPhoto: (bytes, text) => ipcRenderer.invoke('assistente:photo', toBytes(bytes), String(text || '')),
  brainGet: (path, params) => {
    const clean = {};
    for (const [k, v] of Object.entries(params || {})) if (typeof v === 'string') clean[k] = v;
    return ipcRenderer.invoke('assistente:brain-get', String(path), clean);
  },
  brainPost: (path) => ipcRenderer.invoke('assistente:brain-post', String(path)),
  openExternal: (url) => ipcRenderer.invoke('assistente:open-external', String(url)),
  log: (text) => ipcRenderer.send('assistente:log', String(text).slice(0, 2000)),
});
