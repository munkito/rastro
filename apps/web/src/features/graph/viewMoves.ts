/** Lo que hace falta de la cámara de sigma: su evento `updated`. */
export interface CameraLike {
  on(event: 'updated', handler: () => void): unknown
  off(event: 'updated', handler: () => void): unknown
}

/**
 * Avisa con `onMoved` cuando la persona mueve la vista a mano: la rueda, o la cámara moviéndose con un puntero pulsado
 * (arrastrar el fondo, pellizcar). Arrastrar una entidad no mueve la cámara y no cuenta; los encuadres del programa,
 * sin puntero pulsado, tampoco. Los botones de zoom y el teclado los avisa quien los atiende. Devuelve cómo quitarlo.
 */
export function trackViewMoves(el: HTMLElement, camera: CameraLike, onMoved: () => void): () => void {
  let down = 0
  const press = () => void (down += 1)
  // al soltar cualquier puntero se da por terminado: un contador atascado convertiría los encuadres en «movida a mano»
  const release = () => void (down = 0)
  const updated = () => {
    if (down > 0) onMoved()
  }
  el.addEventListener('pointerdown', press)
  window.addEventListener('pointerup', release)
  window.addEventListener('pointercancel', release)
  el.addEventListener('wheel', onMoved, { passive: true })
  camera.on('updated', updated)
  return () => {
    el.removeEventListener('pointerdown', press)
    window.removeEventListener('pointerup', release)
    window.removeEventListener('pointercancel', release)
    el.removeEventListener('wheel', onMoved)
    camera.off('updated', updated)
  }
}
