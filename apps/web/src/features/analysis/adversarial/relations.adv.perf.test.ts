// Pruebas de tiempo: se ejecutan aparte y de una en una (`npm run test:perf`), sin la CPU compartida
// con el resto de ficheros; `npm test` las deja fuera (vite.config.ts).
import { describe, expect, it } from 'vitest'
import { buildIndex, shortestPath } from '../relations'
import type { RelLink } from '../relations'

let n = 0
const L = (s: string, t: string, direction = 'forward'): RelLink => ({ id: `l${++n}`, source_id: s, target_id: t, direction })

describe('F3a-02 tiempos (adversariales)', () => {
  it('F3a-02: con 50.000 entidades responde en menos de 200 ms (mejor de 3)', () => {
    const N = 50_000
    const links: RelLink[] = []
    for (let i = 1; i < N; i++) links.push(L(`n${Math.floor((i - 1) / 2)}`, `n${i}`)) // árbol binario
    for (let i = 0; i < N; i += 7) links.push(L(`n${i}`, `n${(i * 31 + 17) % N}`))
    const idx = buildIndex(links)
    const times: number[] = []
    let p = null
    for (let r = 0; r < 3; r++) {
      const t = performance.now()
      p = shortestPath(idx, 'n0', `n${N - 1}`)
      times.push(performance.now() - t)
    }
    expect(p).not.toBeNull()
    expect(Math.min(...times)).toBeLessThan(200)
  })
  it('F3a-02: 50.000 entidades sin camino (peor caso, recorre todo) en menos de 200 ms', () => {
    const N = 50_000
    const links: RelLink[] = []
    for (let i = 1; i < N; i++) links.push(L(`n${i - 1}`, `n${i}`))
    const idx = buildIndex(links)
    const times: number[] = []
    for (let r = 0; r < 3; r++) {
      const t = performance.now()
      expect(shortestPath(idx, 'n0', 'isla', { directed: true })).toBeNull()
      times.push(performance.now() - t)
    }
    expect(Math.min(...times)).toBeLessThan(200)
  })
})
