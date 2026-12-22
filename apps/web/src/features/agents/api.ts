/** Tokens personales y solicitudes del agente (docs/api/F7.md). */
import { api } from '@/lib/api'

export type TokenScope = 'read' | 'read_write'
export type TokenStatus = 'active' | 'expired' | 'revoked'

export interface AgentToken {
  id: string
  name: string
  prefix: string
  scope: TokenScope
  status: TokenStatus
  expires_at: string
  created_at: string
  last_used_at: string | null
  last_used_ip: string | null
  revoked_at: string | null
  revoked_reason: string | null
}
/** Respuesta de crear: el token entero, que no se vuelve a mostrar. */
export type CreatedAgentToken = AgentToken & { token: string }

export interface CreateTokenBody {
  name: string
  scope: TokenScope
  expires_in_days: 7 | 30 | 90
  current_password: string
  /** Código de 6 cifras; obligatorio si el usuario tiene el MFA activo (F13). */
  totp?: string
}

export const TOKENS_KEY = ['agent-tokens'] as const
/** `mcp_enabled`: si el servidor MCP está encendido en el despliegue (`RASTRO_MCP_ENABLED`). */
export interface AgentTokenList {
  items: AgentToken[]
  mcp_enabled: boolean
}
export const listTokens = () => api<AgentTokenList>('/me/agent-tokens')
export const createToken = (body: CreateTokenBody) => api<CreatedAgentToken>('/me/agent-tokens', { method: 'POST', body })
export const revokeToken = (id: string) => api(`/me/agent-tokens/${encodeURIComponent(id)}`, { method: 'DELETE' })

export type RequestStatus = 'pending' | 'approved' | 'rejected' | 'expired' | 'failed' | 'cancelled'
export type RequestReason = 'personal_data' | 'quota' | 'disclaimer' | 'active' | 'machine'

export interface AgentRequestEntity {
  id: string
  type_id: string
  value: string
}

export interface AgentRequest {
  id: string
  kind: 'transform' | 'machine'
  status: RequestStatus
  auto: boolean
  token: { id: string; name: string; prefix: string }
  case_id: string
  graph_id: string
  /** Nombre del transform o de la machine, y del grafo (docs/api/F7.md §2.1). */
  transform_name: string
  /** `null` si el usuario ya no tiene acceso al caso (`access_lost`). */
  graph_name: string | null
  /** El usuario ya no es miembro del caso: el detalle llega con `entities: []` (docs/api/F7.md §2.2). */
  access_lost?: boolean
  transform: { id: string; version: string; display_name: string } | null
  machine: { ref: string; display_name: string; definition_sha256: string } | null
  /** Solo en el detalle. */
  entities?: AgentRequestEntity[]
  /** En la lista; en el detalle, al menos cuando se perdió el acceso. */
  entity_count?: number
  settings?: Record<string, unknown>
  limit?: number | null
  reasons: RequestReason[]
  disclaimer?: { id: string; text: string } | null
  /** Pasos de una machine que pedirían confirmación. */
  confirm_steps?: Array<{ id: string; name: string; ref: string; reasons: Array<'api_key' | 'personal_data'> }>
  disclaimers?: Array<{ id: string; text: string }>
  /** Lo que escribió el agente: sin verificar. */
  reason_text: string | null
  expires_at: string
  created_at: string
  decided_by: string | null
  decided_at: string | null
  run_id: string | null
  machine_run_id: string | null
  error_code: string | null
}

export interface AgentRequestList {
  items: AgentRequest[]
  pending: number
}

export const REQUESTS_KEY = ['agent-requests'] as const
/** Cada cuánto se refresca la lista de solicitudes y el contador del menú. */
export const REQUESTS_POLL_MS = 30_000
export const listRequests = (limit = 50) => api<AgentRequestList>('/agent-requests', { query: { limit } })
export const getRequest = (id: string) => api<AgentRequest>(`/agent-requests/${encodeURIComponent(id)}`)
export const approveRequest = (id: string) => api<AgentRequest>(`/agent-requests/${encodeURIComponent(id)}/approve`, { method: 'POST' })
export const rejectRequest = (id: string) => api<AgentRequest>(`/agent-requests/${encodeURIComponent(id)}/reject`, { method: 'POST' })
