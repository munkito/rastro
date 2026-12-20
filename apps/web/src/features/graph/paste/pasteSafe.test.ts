import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { EntityType } from '@/lib/catalog.generated'
import { useGraphStore } from '../store'
import { FakeServer } from '../sync/fakeServer'
import { buildDetectors, hasUntrusted, parsePaste } from './detect'
import { DETECT_TYPES } from './detectFixtures'
import { PASTE_BUDGET_MS, isOverBudget, parsePasteSafe, pasteConfig, workerRunner } from './pasteSafe'
import type { PasteJob, PasteRunner } from './pasteSafe'

const HOSTILE = { ...DETECT_TYPES[0]!, id: 'acme.Evil', display_name: 'Evil', regex_detect: '^(a+)+$', detect_priority: 99 } as unknown as EntityType
const MIXED = [...DETECT_TYPES, HOSTILE]
const st = () => useGraphStore.getState()
const real = { ...pasteConfig }

/** Ejecutor que no contesta nunca: lo que hace un `^(a+)+$` contra `aaaa…!`. */
function hangingRunner() {
  const cancel = vi.fn()
  const runner = vi.fn<PasteRunner>((): PasteJob => ({ promise: new Promise(() => {}), cancel }))
  return { runner, cancel }
}

beforeEach(() => vi.useFakeTimers())
afterEach(() => {
  vi.useRealTimers()
  Object.assign(pasteConfig, real)
  st().close()
})

describe('confianza de los detectores', () => {
  it('los tipos del núcleo son de fiar y los de un paquete instalado no', () => {
    const ds = buildDetectors(MIXED)
    expect(ds.find((d) => d.typeId === 'rastro.Domain')!.trusted).toBe(true)
    expect(ds.find((d) => d.typeId === 'acme.Evil')!.trusted).toBe(false)
    expect(hasUntrusted(ds)).toBe(true)
    expect(hasUntrusted(buildDetectors(DETECT_TYPES))).toBe(false)
  })
})

describe('parsePasteSafe', () => {
  it('con solo el núcleo no usa ningún worker', async () => {
    const { runner } = hangingRunner()
    pasteConfig.runner = runner
    const s = await parsePasteSafe('192.0.2.1', buildDetectors(DETECT_TYPES), true)
    expect(runner).not.toHaveBeenCalled()
    expect(s.degraded).toBe(false)
    expect(s.result.items).toEqual([{ value: '192.0.2.1', typeId: 'rastro.IPv4Address' }])
  })

  it('con un detector de paquete usa el ejecutor y devuelve su resultado', async () => {
    const result = { items: [{ value: 'aaa', typeId: 'acme.Evil' }], ignored: 0, duplicates: 0 }
    const runner = vi.fn<PasteRunner>(() => ({ promise: Promise.resolve(result), cancel: vi.fn() }))
    pasteConfig.runner = runner
    const s = await parsePasteSafe('aaa', buildDetectors(MIXED), true)
    expect(s).toEqual({ result, degraded: false })
    expect(runner.mock.calls[0]![0].detectors.map((d) => d.typeId)).toContain('acme.Evil')
  })

  it('pasado el presupuesto termina el worker y repite con solo el núcleo', async () => {
    const { runner, cancel } = hangingRunner()
    pasteConfig.runner = runner
    const p = parsePasteSafe(`${'a'.repeat(40)}!\n192.0.2.1`, buildDetectors(MIXED), true)
    await vi.advanceTimersByTimeAsync(PASTE_BUDGET_MS - 1)
    expect(cancel).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(2)
    const s = await p
    expect(cancel).toHaveBeenCalledTimes(1)
    expect(s.degraded).toBe(true)
    expect(s.result).toEqual(parsePaste(`${'a'.repeat(40)}!\n192.0.2.1`, buildDetectors(DETECT_TYPES), true))
    expect(s.result.items.some((i) => i.typeId === 'acme.Evil')).toBe(false)
  })

  it('si el worker falla también degrada, sin evaluar nunca el patrón del paquete aquí', async () => {
    pasteConfig.runner = () => ({ promise: Promise.reject(new Error('x')), cancel: vi.fn() })
    const spy = vi.spyOn(RegExp.prototype, 'test')
    const s = await parsePasteSafe('aaa', buildDetectors(MIXED), true)
    expect(s.degraded).toBe(true)
    expect(spy.mock.contexts.some((re) => (re as RegExp).source === '^(a+)+$')).toBe(false)
    spy.mockRestore()
  })

  it('sin Worker disponible (jsdom) degrada en vez de ejecutar el patrón en el hilo principal', async () => {
    pasteConfig.runner = workerRunner
    const s = await parsePasteSafe('aaa', buildDetectors(MIXED), true)
    expect(s.degraded).toBe(true)
  })
})

describe('parsePasteSafe: cancelar y recordar', () => {
  it('al abortar cancela el trabajo y rechaza con AbortError', async () => {
    const { runner, cancel } = hangingRunner()
    pasteConfig.runner = runner
    const ctl = new AbortController()
    const p = parsePasteSafe('a', buildDetectors(MIXED), true, ctl.signal)
    const caught = p.catch((e: unknown) => e)
    ctl.abort()
    expect(((await caught) as Error).name).toBe('AbortError')
    expect(cancel).toHaveBeenCalledTimes(1)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('tras agotar el presupuesto con unos detectores, los siguientes pegados van directos a degradado', async () => {
    const { runner } = hangingRunner()
    pasteConfig.runner = runner
    const ds = buildDetectors(MIXED)
    const p = parsePasteSafe('a', ds, true)
    await vi.advanceTimersByTimeAsync(PASTE_BUDGET_MS + 1)
    await p
    expect(isOverBudget(ds)).toBe(true)
    const again = await parsePasteSafe('b', ds, true)
    expect(again.degraded).toBe(true)
    expect(runner).toHaveBeenCalledTimes(1)
    // otros detectores (otro catálogo) vuelven a intentarlo
    expect(isOverBudget(buildDetectors(MIXED))).toBe(false)
  })
})

describe('pegar con detectores de paquetes (store)', () => {
  const open = async () => {
    await st().open({ transport: new FakeServer(), types: MIXED, icons: {}, readOnly: false })
  }

  it('al agotarse el presupuesto crea las entidades del núcleo y avisa', async () => {
    const { runner, cancel } = hangingRunner()
    pasteConfig.runner = runner
    await open()
    const p = st().pasteText('192.0.2.1\nejemplo.com', { x: 0, y: 0 })
    await vi.advanceTimersByTimeAsync(PASTE_BUDGET_MS + 1)
    const r = await p
    expect(cancel).toHaveBeenCalled()
    expect(r!.items).toHaveLength(2)
    expect(st().engine!.model.entities.size).toBe(2)
    expect(st().notice).toMatchObject({ code: 'pasted', created: 2, degraded: true })
    expect(st().pasting).toBe(false)
  })

  it('pasado ~300 ms marca «pegando» y lo quita al terminar', async () => {
    const { runner } = hangingRunner()
    pasteConfig.runner = runner
    await open()
    const p = st().pasteText('192.0.2.1', { x: 0, y: 0 })
    await vi.advanceTimersByTimeAsync(299)
    expect(st().pasting).toBe(false)
    await vi.advanceTimersByTimeAsync(2)
    expect(st().pasting).toBe(true)
    await vi.advanceTimersByTimeAsync(PASTE_BUDGET_MS)
    await p
    expect(st().pasting).toBe(false)
  })

  it('dos pegados seguidos se aplican en orden', async () => {
    const order: string[] = []
    pasteConfig.runner = (req) => ({
      promise: new Promise((res) => setTimeout(() => res({ items: [{ value: req.text, typeId: 'rastro.Phrase' }], ignored: 0, duplicates: 0 }), req.text === 'uno' ? 500 : 10)),
      cancel: () => {},
    })
    await open()
    const a = st().pasteText('uno', { x: 0, y: 0 }).then(() => order.push('uno'))
    const b = st().pasteText('dos', { x: 0, y: 0 }).then(() => order.push('dos'))
    await vi.advanceTimersByTimeAsync(1000)
    await Promise.all([a, b])
    expect(order).toEqual(['uno', 'dos'])
  })

  it('si el grafo se cierra mientras se analiza, no se crea nada', async () => {
    const { runner } = hangingRunner()
    pasteConfig.runner = runner
    await open()
    const p = st().pasteText('192.0.2.1', { x: 0, y: 0 })
    st().close()
    await vi.advanceTimersByTimeAsync(PASTE_BUDGET_MS + 1)
    expect(await p).toBeNull()
  })

  it('con dos pegados en cola, «pegando» no se apaga entre uno y otro', async () => {
    pasteConfig.runner = (req) => ({
      promise: new Promise((res) => setTimeout(() => res({ items: [{ value: req.text, typeId: 'rastro.Phrase' }], ignored: 0, duplicates: 0 }), 400)),
      cancel: () => {},
    })
    await open()
    const seen: boolean[] = []
    const unsub = useGraphStore.subscribe((s) => seen.push(s.pasting))
    const a = st().pasteText('uno', { x: 0, y: 0 })
    const b = st().pasteText('dos', { x: 0, y: 0 })
    await vi.advanceTimersByTimeAsync(2000)
    await Promise.all([a, b])
    unsub()
    // se enciende una vez y se apaga una vez, al terminar los dos
    const changes = seen.filter((v, i) => v !== (i ? seen[i - 1] : false))
    expect(changes).toEqual([true, false])
    expect(st().pasting).toBe(false)
  })
})

