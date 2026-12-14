// Tecla de falar (push-to-talk): barra de espaço ou clicar e segurar a esfera.
// Puro: recebe eventos simples e chama send({type:'ptt', state}).

/**
 * createPtt({ send, isTyping, isMuted })
 * - Envia 'down' uma vez (ignora a repetição da tecla) e 'up' ao soltar ou perder o foco.
 * - Não faz nada com o foco num campo de texto nem com o microfone mudo.
 */
export function createPtt({ send, isTyping = () => false, isMuted = () => false }) {
  let down = false;

  function press() {
    if (down || isMuted()) return;
    down = true;
    send({ type: 'ptt', state: 'down' });
  }
  function release() {
    if (!down) return;
    down = false;
    send({ type: 'ptt', state: 'up' });
  }
  const isSpace = (e) => e && (e.code === 'Space' || e.key === ' ');

  return {
    /** Retorna true quando a tecla foi tratada aqui. */
    keyDown(e) {
      if (!isSpace(e) || isTyping()) return false;
      if (typeof e.preventDefault === 'function') e.preventDefault(); // nada de rolar a página ou "clicar" o botão em foco
      if (!e.repeat) press();
      return true;
    },
    keyUp(e) {
      if (!isSpace(e) || (isTyping() && !down)) return false;
      if (typeof e.preventDefault === 'function') e.preventDefault();
      release();
      return true;
    },
    pointerDown: press,
    pointerUp: release,
    blur: release,
    release,
    isDown: () => down,
  };
}
