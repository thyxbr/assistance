// Webcam: imagem ao vivo e uma foto JPEG com o lado maior de até 1.568 px.
// fitSize é puro; o resto só roda na página.

export const MAX_SIDE = 1568;

export function fitSize(width, height, max = MAX_SIDE) {
  if (!(width > 0) || !(height > 0)) return { width: 0, height: 0 };
  const scale = Math.min(1, max / Math.max(width, height));
  return { width: Math.round(width * scale), height: Math.round(height * scale) };
}

export async function openCamera() {
  return navigator.mediaDevices.getUserMedia({
    video: { width: { ideal: 1920 }, height: { ideal: 1080 } },
    audio: false,
  });
}

export function stopStream(stream) {
  if (stream) for (const t of stream.getTracks()) t.stop();
}

async function ready(video) {
  if (video.readyState < 2) {
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('A câmera não respondeu.')), 8000);
      video.addEventListener('loadeddata', () => { clearTimeout(timer); resolve(); }, { once: true });
    });
  }
}

/** Uma foto do <video> já ligado: {bytes: Uint8Array (JPEG), url: blob URL, width, height}. */
export async function captureFrame(video) {
  await ready(video);
  const { width, height } = fitSize(video.videoWidth, video.videoHeight);
  if (!width) throw new Error('A câmera não mandou imagem.');
  const canvas = document.createElement('canvas');
  canvas.width = width; canvas.height = height;
  canvas.getContext('2d').drawImage(video, 0, 0, width, height);
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.88));
  if (!blob) throw new Error('Não consegui gerar a foto.');
  return { bytes: new Uint8Array(await blob.arrayBuffer()), url: URL.createObjectURL(blob), width, height };
}

/** Liga a câmera, espera a exposição assentar, tira uma foto e desliga. */
export async function takePhoto() {
  const stream = await openCamera();
  const video = document.createElement('video');
  video.muted = true; video.playsInline = true; video.srcObject = stream;
  try {
    await video.play();
    await ready(video);
    await new Promise((r) => setTimeout(r, 400));
    return await captureFrame(video);
  } finally {
    stopStream(stream);
    video.srcObject = null;
  }
}
