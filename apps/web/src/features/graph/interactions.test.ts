import Graph from 'graphology'
import type { GraphSigma } from './sigmaConfig'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { bindInteractions, distToSegment } from './interactions'
import type { Overlay } from './interactions'
import { useGraphStore } from './store'

describe('distToSegment (clic sobre un enlace)', () => {
  it('mide al segmento, no a la recta', () => {
    expect(distToSegment(5, 3, 0, 0, 10, 0)).toBe(3)
    expect(distToSegment(-4, 3, 0, 0, 10, 0)).toBe(5)
    expect(distToSegment(1, 1, 2, 2, 2, 2)).toBeCloseTo(Math.SQRT2)
  })
})

type Handler = (p: unknown) => void

/** Sigma de pega: solo lo que usan los gestos. */
function fakeSigma() {
  const handlers: Record<string, Handler> = {}
  const camera = { enabledPanning: true, cancelAnimation: vi.fn() }
  const graph = new Graph()
  graph.addNode('a', { x: 0, y: 0 })
  graph.addNode('b', { x: 100, y: 0 })
  const sigma = {
    getContainer: () => document.createElement('div'),
    getCamera: () => camera,
    getGraph: () => graph,
    on: (n: string, f: Handler) => void (handlers[n] = f),
    off: () => undefined,
    viewportToGraph: (p: unknown) => p,
    graphToViewport: (p: unknown) => p,
  } as unknown as GraphSigma
  return { sigma, handlers, camera }
}

const mouse = (type: string, x: number, y: number) => window.dispatchEvent(new MouseEvent(type, { clientX: x, clientY: y }))

describe('gestos del lienzo (revisión de frontend F1)', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    useGraphStore.getState().setSelectMode(false)
  })

  it('el enlace escucha pointermove/up/cancel en captura y quita los mismos oyentes; el pan se apaga durante el gesto', () => {
    const add = vi.spyOn(window, 'addEventListener')
    const remove = vi.spyOn(window, 'removeEventListener')
    const { sigma, handlers, camera } = fakeSigma()
    const overlays: Overlay[] = []
    bindInteractions(sigma, (o) => overlays.push(o))
    handlers.nodeDragStart!({ node: 'a', allDraggedNodes: ['a'], event: { original: { shiftKey: true } }, preventSigmaDefault: vi.fn() })
    for (const t of ['pointermove', 'pointerup', 'pointercancel']) {
      expect(add).toHaveBeenCalledWith(t, expect.any(Function), { capture: true })
    }
    expect(camera.enabledPanning).toBe(false)
    mouse('pointermove', 40, 5)
    expect(overlays.at(-1)).toMatchObject({ kind: 'link', x1: 40, y1: 5 })
    mouse('pointerup', 100, 0)
    expect(overlays.at(-1)).toBeNull()
    for (const t of ['pointermove', 'pointerup', 'pointercancel']) {
      expect(remove).toHaveBeenCalledWith(t, expect.any(Function), { capture: true })
    }
    // el pan vuelve tras el `mouseup` de sigma y se corta su inercia
    expect(camera.enabledPanning).toBe(false)
    vi.runAllTimers()
    expect(camera.enabledPanning).toBe(true)
    expect(camera.cancelAnimation).toHaveBeenCalled()
  })

  it('un oyente de burbuja en window no ve lo que sigma frena en document, pero el de captura sí', () => {
    const seen: string[] = []
    const bubble = () => seen.push('burbuja')
    const capture = () => seen.push('captura')
    const stopper = (e: Event) => e.stopPropagation()
    window.addEventListener('pointermove', bubble)
    window.addEventListener('pointermove', capture, { capture: true })
    document.addEventListener('pointermove', stopper)
    document.body.dispatchEvent(new MouseEvent('pointermove', { bubbles: true }))
    document.removeEventListener('pointermove', stopper)
    window.removeEventListener('pointermove', bubble)
    window.removeEventListener('pointermove', capture, { capture: true })
    expect(seen).toEqual(['captura'])
  })

  it('el doble clic solo cuenta sobre el mismo nodo', () => {
    const { sigma, handlers } = fakeSigma()
    bindInteractions(sigma, () => undefined)
    const edit = vi.spyOn(useGraphStore.getState(), 'startEdit').mockImplementation(() => undefined)
    const dbl = (node: string) => handlers.doubleClickNode!({ node, event: { preventSigmaDefault: vi.fn() } })
    const click = (node: string) => handlers.clickNode!({ node, event: { original: {} } })
    click('a')
    dbl('b')
    expect(edit).not.toHaveBeenCalled()
    click('a')
    dbl('a')
    expect(edit).toHaveBeenCalledWith('a')
  })

  it('Ctrl y dos clics rápidos en nodos distintos suman a la selección (no la sustituyen)', () => {
    const { sigma, handlers } = fakeSigma()
    bindInteractions(sigma, () => undefined)
    const select = vi.spyOn(useGraphStore.getState(), 'select').mockImplementation(() => undefined)
    handlers.clickNode!({ node: 'a', event: { original: {} } })
    handlers.doubleClickNode!({ node: 'b', event: { original: { ctrlKey: true }, preventSigmaDefault: vi.fn() } })
    expect(select).toHaveBeenLastCalledWith(['b'], 'toggle')
    select.mockRestore()
  })

  it('en modo selección arrastrar el fondo dibuja el rectángulo sin Mayús; fuera de él no', () => {
    const { sigma, handlers } = fakeSigma()
    const overlays: Overlay[] = []
    bindInteractions(sigma, (o) => overlays.push(o))
    const down = () => handlers.downStage!({ event: { original: { shiftKey: false, altKey: false, ctrlKey: false, metaKey: false, clientX: 5, clientY: 5 } } })
    down()
    mouse('pointermove', 50, 50)
    expect(overlays).toHaveLength(0)
    useGraphStore.getState().setSelectMode(true)
    down()
    mouse('pointermove', 50, 50)
    expect(overlays.at(-1)).toMatchObject({ kind: 'rect' })
    mouse('pointerup', 50, 50)
    expect(overlays.at(-1)).toBeNull()
  })

  it('tras un gesto, el «doble clic» que sigma cuenta por el soltar no acerca la vista', () => {
    const { sigma, handlers } = fakeSigma()
    bindInteractions(sigma, () => undefined)
    handlers.nodeDragStart!({ node: 'a', allDraggedNodes: ['a'], event: { original: { shiftKey: true } }, preventSigmaDefault: vi.fn() })
    mouse('pointerup', 0, 0)
    const prevent = vi.fn()
    handlers.doubleClickStage!({ event: { preventSigmaDefault: prevent } })
    expect(prevent).toHaveBeenCalled()
    vi.advanceTimersByTime(1000)
    vi.spyOn(performance, 'now').mockReturnValue(performance.now() + 1000)
    const later = vi.fn()
    handlers.doubleClickStage!({ event: { preventSigmaDefault: later } })
    expect(later).not.toHaveBeenCalled()
  })
})
