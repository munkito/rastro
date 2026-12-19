export interface MoveTimers {
  set: (fn: () => void, ms: number) => unknown
  clear: (h: unknown) => void
  now: () => number
}

const realTimers: MoveTimers = {
  set: (fn, ms) => setTimeout(fn, ms),
  clear: (h) => clearTimeout(h as ReturnType<typeof setTimeout>),
  now: () => Date.now(),
}

export type MovePositions = { id: string; x: number; y: number }[]

/**
 * Agrupa los movimientos (F1-12): arrastrar un nodo genera una posición por fotograma, pero al
 * servidor solo llega una operación `move` cuando el nodo lleva `delay` ms quieto, o al soltarlo.
 * Cada nodo tiene su propio temporizador; los que vencen a la vez salen en una sola operación.
 */
export class MoveBatcher {
  private readonly dirty = new Map<string, { x: number; y: number; at: number }>()
  private readonly timers = new Map<string, unknown>()

  constructor(
    private readonly emit: (positions: MovePositions) => void,
    readonly delay = 500,
    private readonly t: MoveTimers = realTimers,
  ) {}

  isDirty(id: string): boolean {
    return this.dirty.has(id)
  }

  ids(): string[] {
    return [...this.dirty.keys()]
  }

  move(id: string, x: number, y: number): void {
    this.dirty.set(id, { x, y, at: this.t.now() })
    const old = this.timers.get(id)
    if (old !== undefined) this.t.clear(old)
    this.timers.set(id, this.t.set(() => this.onTimer(), this.delay))
  }

  private onTimer(): void {
    const now = this.t.now()
    const due = [...this.dirty].filter(([, v]) => now - v.at >= this.delay).map(([id]) => id)
    this.flush(due)
  }

  /** Envía ya las posiciones pendientes (de `ids`, o de todos). */
  flush(ids?: string[]): void {
    const out: MovePositions = []
    for (const id of ids ?? [...this.dirty.keys()]) {
      const v = this.dirty.get(id)
      if (!v) continue
      out.push({ id, x: v.x, y: v.y })
      this.dirty.delete(id)
      const h = this.timers.get(id)
      if (h !== undefined) this.t.clear(h)
      this.timers.delete(id)
    }
    if (out.length) this.emit(out)
  }

  /** Descarta lo pendiente de un nodo (se borró o se deshizo). */
  forget(id: string): void {
    this.dirty.delete(id)
    const h = this.timers.get(id)
    if (h !== undefined) this.t.clear(h)
    this.timers.delete(id)
  }

  dispose(): void {
    for (const h of this.timers.values()) this.t.clear(h)
    this.timers.clear()
    this.dirty.clear()
  }
}
