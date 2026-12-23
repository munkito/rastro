// Pruebas de tiempo: se ejecutan aparte y de una en una (`npm run test:perf`), sin la CPU compartida
// con el resto de ficheros; `npm test` las deja fuera (vite.config.ts).
import { describe, expect, it } from 'vitest'
import { buildIndex, shortestPath, type RelLink } from './relations'

const L = (id: string, s: string, t: string, direction = 'forward'): RelLink => ({ id, source_id: s, target_id: t, direction })

describe('camino más corto (F3a-02), tiempos', () => {
  it('50.000 entidades en cadena: del orden de un BFS a mano sobre los mismos enlaces', () => {
    const n = 50_000
    const big: RelLink[] = []
    for (let i = 1; i < n; i++) big.push(L(`l${i}`, `n${i - 1}`, `n${i}`))
    for (let i = 0; i < 50_000; i++) big.push(L(`r${i}`, `n${i % n}`, `n${(i * 7919) % n}`))
    // la mejor de 3 medidas: con todos los ficheros de prueba en paralelo, una sola mide la CPU compartida
    const bestOf = (f: () => void): number => {
      let b = Infinity
      for (let k = 0; k < 3; k++) {
        const t = performance.now()
        f()
        b = Math.min(b, performance.now() - t)
      }
      return b
    }
    // Referencia de la misma ejecución (sin umbrales absolutos): una lista de adyacencia y un BFS escritos a mano
    // sobre los mismos enlaces. Un coste cuadrático la superaría por miles de veces.
    const ref = bestOf(() => {
      const adj = new Map<string, string[]>()
      for (const l of big) {
        for (const [a, b] of [[l.source_id, l.target_id], [l.target_id, l.source_id]] as const) {
          const xs = adj.get(a)
          if (xs) xs.push(b)
          else adj.set(a, [b])
        }
      }
      const seen = new Set(['n0'])
      const queue = ['n0']
      for (let i = 0; i < queue.length; i++) for (const b of adj.get(queue[i]!) ?? []) if (!seen.has(b)) { seen.add(b); queue.push(b) }
    })
    let p = null
    const best = bestOf(() => {
      p = shortestPath(buildIndex(big), 'n0', `n${n - 1}`)
    })
    expect(best).toBeLessThan(10 * ref + 50)
    expect(p).not.toBeNull()
  })
})
