import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { vi } from 'vitest'
import type { EntityType } from '@/lib/catalog.generated'
import { mockFetch } from '@/test/utils'
import { useGraphStore } from '../../store'
import { FakeServer } from '../../sync/fakeServer'
import { entity } from '../../sync/testkit'
import type { Entity, Link } from '../../sync/types'
import { sockets, useRuns } from '../../../transforms/runs'
import type { TransformInfo } from '../../../transforms/api'
import type { EntityFact } from './facts'

export const Domain = {
  id: 'rastro.Domain', display_name: 'Dominio', display_name_en: 'Domain', category: 'infra', base: null, ancestors: [],
  value_property: 'name', display_property: 'name', normalizer: 'none', sample_value: 'a.com', regex_detect: null, detect_priority: 0, icon: 'x',
  properties: [{ name: 'name', type: 'string', required: true, matching: 'strict', validation: null }],
} as unknown as EntityType

export const link = (id: string, s: string, t: string, label = ''): Link => ({
  id, source_id: s, target_id: t, label, properties: {}, direction: 'forward', style: 'solid', thickness: 1, color: null, count: 1,
})

export const fact = (over: Partial<EntityFact> = {}): EntityFact => ({
  package: 'p', id: 'f', label: 'Dato', label_en: 'Datum', property: ['k'], format: 'text', from: [], ...over,
})

export const tr = (id: string, over: Partial<TransformInfo> = {}): TransformInfo => ({
  id, version: '1', display_name: `T-${id}`, description: '', set: 's', source: `src-${id}`, inputs: ['rastro.Domain'], outputs: [],
  settings: {}, personal_data: false, active: false, disclaimer: null, disclaimer_accepted: true, requires_api_key: null,
  has_api_key: true, applies_to: ['rastro.Domain'], quota: { daily: null, monthly: null, used: { day: 0, month: 0 } }, ...over,
})

export async function openGraph(seed: Entity[], links: Link[] = [], readOnly = false) {
  const server = new FakeServer()
  server.seed(seed, links)
  await useGraphStore.getState().open({ transport: server, types: [Domain], icons: {}, readOnly })
  return server
}

export const dom = (id: string, over: Partial<Entity> = {}) => entity(id, { type_id: 'rastro.Domain', ...over })

export const wrap = (ui: ReactElement) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>)

export interface Net {
  fn: ReturnType<typeof mockFetch>
  urls: () => string[]
  posts: () => { url: string; body: Record<string, unknown> }[]
}

/** fetch falso: catálogo, listado de transforms y POST /runs (configurable). */
export function net(details: Record<string, EntityFact[]>, transforms: TransformInfo[] = [], post?: (url: string, body: Record<string, unknown>) => { status?: number; body?: unknown }): Net {
  const fn = mockFetch((url, init) => {
    if (url.includes('/catalog/entity-details')) return { body: details }
    if (url.includes('/transforms')) return { body: transforms }
    if (init.method === 'POST' && url.includes('/runs')) {
      const body = JSON.parse(String(init.body)) as Record<string, unknown>
      if (post) return post(url, body)
      return {
        body: {
          id: `r-${body.transform_id}`, graph_id: 'g', transform_id: body.transform_id, transform_version: '1', status: 'queued', limit: 12,
          total: 1, finished: 0, failed: 0, created_at: null, jobs: [],
        },
      }
    }
    return { status: 404, body: {} }
  })
  return {
    fn,
    urls: () => fn.mock.calls.map((c) => String(c[0])),
    posts: () =>
      fn.mock.calls
        .filter((c) => (c[1] as RequestInit | undefined)?.method === 'POST')
        .map((c) => ({ url: String(c[0]), body: JSON.parse(String((c[1] as RequestInit).body)) as Record<string, unknown> })),
  }
}

export function resetRuns() {
  sockets.make = () => ({ close() {}, onmessage: null, onclose: null }) as unknown as WebSocket
  useRuns.setState({ graphId: null, runs: [], panelOpen: false, menu: null, pendingDisclaimer: null })
  useRuns.getState().bind('g')
}

export const after = () => {
  vi.unstubAllGlobals()
  useGraphStore.getState().close()
}
