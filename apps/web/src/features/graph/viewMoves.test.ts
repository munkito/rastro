import { describe, expect, it, vi } from 'vitest'
import { trackViewMoves } from './viewMoves'

function fakeCamera() {
  const handlers = new Set<() => void>()
  return {
    on: (_e: 'updated', h: () => void) => void handlers.add(h),
    off: (_e: 'updated', h: () => void) => void handlers.delete(h),
    move: () => handlers.forEach((h) => h()),
    count: () => handlers.size,
  }
}
const pointer = (type: string) => new Event(type)

describe('qué cuenta como «el usuario movió la vista» (machines: encuadrar solo o ofrecerlo)', () => {
  it('arrastrar el fondo (la cámara se mueve con el puntero pulsado) cuenta', () => {
    const el = document.createElement('div')
    const cam = fakeCamera()
    const moved = vi.fn()
    trackViewMoves(el, cam, moved)
    el.dispatchEvent(pointer('pointerdown'))
    cam.move()
    window.dispatchEvent(pointer('pointerup'))
    expect(moved).toHaveBeenCalled()
  })

  it('arrastrar una entidad (puntero pulsado, la cámara quieta) no cuenta', () => {
    const el = document.createElement('div')
    const moved = vi.fn()
    trackViewMoves(el, fakeCamera(), moved)
    el.dispatchEvent(pointer('pointerdown'))
    el.dispatchEvent(pointer('pointermove'))
    window.dispatchEvent(pointer('pointerup'))
    expect(moved).not.toHaveBeenCalled()
  })

  it('un encuadre o una animación del programa (sin puntero) no cuenta; la rueda sí', () => {
    const el = document.createElement('div')
    const cam = fakeCamera()
    const moved = vi.fn()
    trackViewMoves(el, cam, moved)
    cam.move()
    expect(moved).not.toHaveBeenCalled()
    el.dispatchEvent(new Event('wheel'))
    expect(moved).toHaveBeenCalledTimes(1)
  })

  it('al soltar, la cámara que se mueve después (inercia de un encuadre) ya no cuenta; y se limpia', () => {
    const el = document.createElement('div')
    const cam = fakeCamera()
    const moved = vi.fn()
    const off = trackViewMoves(el, cam, moved)
    el.dispatchEvent(pointer('pointerdown'))
    window.dispatchEvent(pointer('pointercancel'))
    cam.move()
    expect(moved).not.toHaveBeenCalled()
    off()
    expect(cam.count()).toBe(0)
  })
})
