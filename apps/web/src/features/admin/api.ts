import { api } from '@/lib/api'
import type { AuditEntry, GlobalRole, User } from '@/lib/types'

export const listUsers = () => api<User[]>('/users')
export const createUser = (body: { username: string; password: string; role: GlobalRole; locale?: string }) =>
  api<User>('/users', { method: 'POST', body })

export interface AuditQuery {
  action?: string
  /** `user`, `agent` o `system` (docs/api/F7.md §4). */
  actor_kind?: string
  case_id?: string
  before_id?: number | string
  limit: number
}
export const listAudit = (q: AuditQuery) => api<AuditEntry[]>('/audit', { query: { ...q } })

export const AUDIT_ACTIONS = [
  'audit.exported',
  'auth.login',
  'auth.login_failed',
  'auth.logout',
  'auth.mfa_enabled',
  'auth.password_changed',
  'user.created',
  'user.updated',
  'case.created',
  'case.updated',
  'case.deleted',
  'case.member_set',
  'case.member_removed',
  'graph.created',
  'graph.renamed',
  'graph.deleted',
  'agent_token.created',
  'agent_token.revoked',
  'agent.call',
  'agent.request_created',
  'agent.request_approved',
  'agent.request_rejected',
  'agent.request_expired',
  'agent.request_failed',
  'agent.request_cancelled',
] as const
