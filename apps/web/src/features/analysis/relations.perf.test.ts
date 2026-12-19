// Pruebas de tiempo: se ejecutan aparte y de una en una (`npm run test:perf`), sin la CPU compartida
// con el resto de ficheros; `npm test` las deja fuera (vite.config.ts).
import { describe, expect, it } from 'vitest'
import { buildIndex, shortestPath, type RelLink } from './relations'

const L = (id: string, s: string, t: string, direction = 'forward'): RelLink => ({ id, source_id: s, target_id: t, direction })

describe('camino más corto (F3a-02), tiempos', () => {
  it('50.000 entidades en cadena responden en menos de 200 ms', () => {
    const n = 50_000
    const big: RelLink[] = []
    for (let i = 1; i < n; i++) big.push(L(`l${i}`, `n${i - 1}`, `n${i}`))
    for (let i = 0; i < 50_000; i++) big.push(L(`r${i}`, `n${i % n}`, `n${(i * 7919) % n}`))
    // la mejor de 3 medidas: con todos los ficheros de prueba en paralelo, una sola mide la CPU compartida
    let best = Infinity
    let p = null
    for (let k = 0; k < 3; k++) {
      const t = performance.now()
      p = shortestPath(buildIndex(big), 'n0', `n${n - 1}`)
      best = Math.min(best, performance.now() - t)
    }
    expect(best).toBeLessThan(200)
    expect(p).not.toBeNull()
  })
})
