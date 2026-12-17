import { useQuery } from '@tanstack/react-query'
import { fetchMe } from './api'
import type { GlobalRole, User } from '@/lib/types'

export const ME_KEY = ['me'] as const

export function useMe() {
  return useQuery<User | null>({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: 60_000, retry: false })
}

export const canCreateCase = (role: GlobalRole | undefined) => role === 'admin' || role === 'analyst'
export const canSeeUsers = (role: GlobalRole | undefined) => role === 'admin'
export const canSeeAudit = (role: GlobalRole | undefined) => role === 'admin' || role === 'auditor'
