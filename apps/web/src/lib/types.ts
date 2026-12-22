export type GlobalRole = 'admin' | 'analyst' | 'viewer' | 'auditor'
export type CaseRole = 'owner' | 'editor' | 'viewer'
export type LegalBasis =
  | 'consent'
  | 'legal_obligation'
  | 'public_interest'
  | 'legitimate_interest'
  | 'internal_security'
export type CaseStatus = 'open' | 'closed' | 'archived'

export const LEGAL_BASES: LegalBasis[] = [
  'consent',
  'legal_obligation',
  'public_interest',
  'legitimate_interest',
  'internal_security',
]
export const GLOBAL_ROLES: GlobalRole[] = ['admin', 'analyst', 'viewer', 'auditor']
export const CASE_ROLES: CaseRole[] = ['owner', 'editor', 'viewer']

export interface User {
  id: string
  username: string
  role: GlobalRole
  mfa_enabled: boolean
  disabled: boolean
  locale: string
  created_at: string
}

export interface Case {
  id: string
  name: string
  description: string | null
  purpose: string
  legal_basis: LegalBasis
  balancing_text: string | null
  review_date: string | null
  retention_until: string
  status: CaseStatus
  tags: string[]
  created_by: string
  created_at: string
  my_role: CaseRole | null
  /** Si el agente (MCP) puede ver y proponer en el caso; apagado por defecto (docs/api/F7.md §5). */
  agent_access: boolean
}

/** Campos editables de un caso (cuerpo de POST y PATCH). */
export interface CaseInput {
  name: string
  description: string
  purpose: string
  legal_basis: LegalBasis
  balancing_text: string | null
  review_date: string | null
  retention_until: string
  tags: string[]
}

export interface Graph {
  id: string
  case_id: string
  name: string
  version: number
  created_at: string
}

export interface Member {
  user_id: string
  username: string
  role: CaseRole
}

export interface AuditEntry {
  id: number | string
  at: string
  actor: string | null
  actor_kind: string
  action: string
  case_id: string | null
  target: string | null
  details: unknown
}
