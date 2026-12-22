import { api } from '@/lib/api'
import type { Case, CaseInput, CaseRole, Graph, Member } from '@/lib/types'

// La API pagina (100 por defecto, 500 como máximo); de momento basta con los 100 primeros.
export const PAGE_SIZE = 100
export const listCases = () => api<Case[]>('/cases', { query: { limit: PAGE_SIZE } })
export const getCase = (id: string) => api<Case>(`/cases/${id}`)
export const createCase = (body: CaseInput) => api<Case>('/cases', { method: 'POST', body })
export const updateCase = (id: string, body: CaseInput) => api<Case>(`/cases/${id}`, { method: 'PATCH', body })
export const deleteCase = (id: string, confirm: string) =>
  api(`/cases/${id}`, { method: 'DELETE', query: { confirm } })

export const listGraphs = (caseId: string) => api<Graph[]>(`/cases/${caseId}/graphs`, { query: { limit: PAGE_SIZE } })
export const createGraph = (caseId: string, name: string) =>
  api<Graph>(`/cases/${caseId}/graphs`, { method: 'POST', body: { name } })
export const renameGraph = (id: string, name: string) => api<Graph>(`/graphs/${id}`, { method: 'PATCH', body: { name } })
export const deleteGraph = (id: string) => api(`/graphs/${id}`, { method: 'DELETE' })

export const lookupUser = (username: string) =>
  api<{ id: string; username: string }>('/users/lookup', { query: { username } })
export const listMembers = (caseId: string) => api<Member[]>(`/cases/${caseId}/members`)
export const setMember = (caseId: string, userId: string, role: CaseRole) =>
  api(`/cases/${caseId}/members/${userId}`, { method: 'PUT', body: { role } })
export const removeMember = (caseId: string, userId: string) =>
  api(`/cases/${caseId}/members/${userId}`, { method: 'DELETE' })

/** Acceso del agente por caso (docs/api/F7.md §5): solo el dueño o un admin lo cambia. */
export const setCaseAgentAccess = (caseId: string, agent_access: boolean) => api<Case>(`/cases/${encodeURIComponent(caseId)}`, { method: 'PATCH', body: { agent_access } })
