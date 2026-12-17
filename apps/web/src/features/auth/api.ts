import { api, ApiError } from '@/lib/api'
import type { User } from '@/lib/types'

export const login = (body: { username: string; password: string; totp?: string }) =>
  api<User>('/auth/login', { method: 'POST', body, skipUnauthorized: true })

export const logout = () => api('/auth/logout', { method: 'POST' })

export async function fetchMe(): Promise<User | null> {
  try {
    return await api<User>('/auth/me', { skipUnauthorized: true })
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) return null
    throw e
  }
}

export const mfaSetup = (password: string) =>
  api<{ secret: string; otpauth_uri: string }>('/auth/mfa/setup', { method: 'POST', body: { password } })
export const mfaEnable = (totp: string) => api('/auth/mfa/enable', { method: 'POST', body: { totp } })
export const changePassword = (body: { current_password: string; new_password: string }) =>
  api('/auth/password', { method: 'POST', body })
