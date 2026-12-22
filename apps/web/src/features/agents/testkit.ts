import { QueryClient } from '@tanstack/react-query'
import type { AgentRequest, AgentToken } from './api'

export const TOKEN = 'rst_pat_Ab3xK9vQ2mZ7pL4nR8sT1uW6yE0cH5dJ'

export const token = (over: Partial<AgentToken> = {}): AgentToken => ({
  id: 't1', name: 'Claude Code portátil', prefix: 'rst_pat_Ab3x', scope: 'read_write', status: 'active',
  expires_at: '2027-01-20T10:00:00Z', created_at: '2026-12-21T10:00:00Z', last_used_at: null, last_used_ip: null, revoked_at: null, revoked_reason: null, ...over,
})

export const request = (over: Partial<AgentRequest> = {}): AgentRequest => ({
  id: 'r1', kind: 'transform', status: 'pending', auto: false,
  token: { id: 't1', name: 'Claude Code portátil', prefix: 'rst_pat_Ab3x' },
  case_id: 'c1', graph_id: 'g1', transform_name: 'Filtraciones de correo', graph_name: 'Grafo 1',
  transform: { id: 'core.hibp.email_breaches', version: '1.0.0', display_name: 'Filtraciones de correo' },
  machine: null,
  entities: [{ id: 'e1', type_id: 'rastro.EmailAddress', value: 'ana@example.com' }],
  settings: { region: 'eu' }, limit: 12, reasons: ['personal_data', 'quota'],
  disclaimer: { id: 'd1', text: 'Los datos de esta fuente son personales.' },
  reason_text: 'Comprobar si el correo aparece en filtraciones',
  expires_at: new Date(Date.now() + 10 * 60_000).toISOString(), created_at: new Date().toISOString(),
  decided_by: null, decided_at: null, run_id: null, machine_run_id: null, error_code: null, ...over,
})

export const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } })

/** Todo lo que guardan las cachés de TanStack Query, en texto, para buscar secretos. */
export const caches = (qc: QueryClient) =>
  JSON.stringify([qc.getQueryCache().getAll().map((q) => [q.queryKey, q.state.data, q.state.error]), qc.getMutationCache().getAll().map((m) => [m.state.variables, m.state.data, m.state.error])])
