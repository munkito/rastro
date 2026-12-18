import { afterEach, describe, expect, it } from 'vitest'
import { useGraphStore } from './store'
import { FakeServer } from './sync/fakeServer'
import { entity } from './sync/testkit'
import type { Op } from './sync/types'
import { opAddEntities } from './sync/ops'
import { TYPES } from './testTypes'

describe('resultados de transforms en el grafo', () => {
  afterEach(() => useGraphStore.getState().close())

  it('trae lo aplicado por el servidor y pide resaltar solo lo nuevo', async () => {
    const server = new FakeServer()
    server.seed([entity('a')])
    await useGraphStore.getState().open({ transport: server, types: TYPES, icons: {}, readOnly: false })
    await server.external([{ op_id: 'w1', ...opAddEntities([{ tmp_id: 't', type_id: 'rastro.IPv4Address', value: '192.0.2.1', x: 0, y: 0 }]) } as Op])
    await useGraphStore.getState().refreshFromServer()
    const st = useGraphStore.getState()
    expect(st.entityCount).toBe(2)
    expect(st.pulse?.ids).toHaveLength(1)
    expect(st.pulse?.ids[0]).not.toBe('a')
    await useGraphStore.getState().refreshFromServer() // sin novedades: no vuelve a resaltar
    expect(useGraphStore.getState().pulse?.n).toBe(1)
  })
})
