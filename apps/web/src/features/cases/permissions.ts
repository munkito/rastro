import type { Case, GlobalRole } from '@/lib/types'

/** Modificar el caso o sus grafos: admin, u owner/editor que no sea viewer ni auditor global. */
export function canEditCase(c: Pick<Case, 'my_role'>, role: GlobalRole | undefined): boolean {
  if (role === 'admin') return true
  if (role === 'viewer' || role === 'auditor' || !role) return false
  return c.my_role === 'owner' || c.my_role === 'editor'
}

/** Gestionar miembros y borrar el caso: owner o admin. */
export function canManageCase(c: Pick<Case, 'my_role'>, role: GlobalRole | undefined): boolean {
  return role === 'admin' || c.my_role === 'owner'
}
