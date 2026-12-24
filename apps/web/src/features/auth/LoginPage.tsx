import { SourceLink } from '@/app/SourceLink'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Navigate, useNavigate } from 'react-router-dom'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { TextInput } from '@/ui/Field'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import { useDocumentTitle } from '@/lib/useDocumentTitle'
import type { User } from '@/lib/types'
import { login } from './api'
import { ME_KEY, useMe } from './useAuth'

export function LoginPage() {
  const { t } = useTranslation()
  const nav = useNavigate()
  const qc = useQueryClient()
  const me = useMe()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [totp, setTotp] = useState('')
  const [needTotp, setNeedTotp] = useState(false)
  useDocumentTitle(needTotp ? t('login.totp_title') : t('login.title'))

  const mut = useMutation<User, ApiError>({
    mutationFn: () => login({ username, password, ...(needTotp ? { totp: totp.trim() } : {}) }),
    onSuccess: (user) => {
      setPassword('')
      // Nada de la sesión anterior (casos, usuarios, auditoría) sobrevive al cambio de usuario.
      qc.clear()
      qc.setQueryData(ME_KEY, user)
      nav('/cases', { replace: true })
    },
    onError: (e) => {
      if (e.code === 'mfa_required') setNeedTotp(true)
    },
  })

  if (me.data) return <Navigate to="/cases" replace />

  const submit = (e: FormEvent) => {
    e.preventDefault()
    mut.mutate()
  }
  // mfa_required no es un error para el usuario: es el paso siguiente.
  const showError = mut.error && mut.error.code !== 'mfa_required'

  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-s4 p-s4">
      <form
        onSubmit={submit}
        aria-labelledby="login-title"
        className="flex w-full max-w-sm flex-col gap-s4 rounded-lg border border-line bg-panel p-s6"
      >
        <h1 id="login-title" className="text-24 font-semibold">
          {needTotp ? t('login.totp_title') : t('login.title')}
        </h1>
        {needTotp ? (
          <>
            <p className="text-ink-2">{t('login.totp_help')}</p>
            <TextInput
              label={t('login.totp')}
              value={totp}
              onChange={(e) => setTotp(e.target.value)}
              inputMode="numeric"
              autoComplete="one-time-code"
              autoFocus
              required
              className="font-mono"
            />
          </>
        ) : (
          <>
            <TextInput label={t('login.username')} value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus required />
            <TextInput label={t('login.password')} type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
          </>
        )}
        {showError ? <Alert>{errorText(t, mut.error)}</Alert> : null}
        <Button type="submit" variant="primary" size="lg" loading={mut.isPending}>
          {needTotp ? t('login.verify') : t('login.submit')}
        </Button>
        {needTotp && (
          <Button
            variant="ghost"
            onClick={() => {
              setNeedTotp(false)
              setTotp('')
              mut.reset()
            }}
          >
            {t('common.back')}
          </Button>
        )}
      </form>
      <SourceLink />
    </main>
  )
}
