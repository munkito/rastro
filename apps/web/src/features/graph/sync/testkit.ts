import { GraphEngine } from './engine'
import type { EngineOptions, Notice } from './engine'
import { FakeServer } from './fakeServer'
import type { Entity } from './types'

export const entity = (id: string, over: Partial<Entity> = {}): Entity => ({
  id, type_id: 'rastro.Domain', value: id, value_norm: id.toLowerCase(), properties: {}, display_overrides: {},
  weight: 0, bookmark: null, note: '', overlays: [], pinned: false, x: 0, y: 0, ...over,
})

export async function setup(seed: Entity[] = [], opts: EngineOptions = {}) {
  const server = new FakeServer()
  server.seed(seed)
  const notices: Notice[] = []
  const maps: Map<string, string>[] = []
  const engine = new GraphEngine(server, {
    sleep: async () => undefined,
    onNotice: (n) => notices.push(n),
    onIdMap: (m) => maps.push(new Map(m)),
    ...opts,
  })
  await engine.load()
  return { server, engine, notices, maps }
}

/** Estado comparable: sin campos solo del cliente. */
export function snapshot(engine: GraphEngine) {
  const ents = [...engine.model.entities.values()]
    .map((x) => {
      const e = { ...x }
      delete e.provisional
      return e
    })
    .sort((a, b) => a.id.localeCompare(b.id))
  const links = [...engine.model.links.values()].sort((a, b) => a.id.localeCompare(b.id))
  return { ents, links }
}
