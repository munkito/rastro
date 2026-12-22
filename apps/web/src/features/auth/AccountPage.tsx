import { lazy, Suspense, useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { TextInput } from '@/ui/Field'
import { Page, Panel } from '@/ui/Page'
import type { TFunction } from 'i18next'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import { useFocusFirstInvalid } from '@/lib/useFocusInvalid'
import { ApiKeysPanel } from '@/features/admin/ApiKeysPanel'
import { changePassword, mfaEnable, mfaSetup } from './api'
import { ME_KEY, useMe } from './useAuth'

// el panel de tokens de agente (F7 · E6) va en su propio trozo: no pesa en el bundle inicial
const AgentTokensPanel = lazy(() => import('@/features/agents/AgentTokensPanel').then((m) => ({ default: m.AgentTokensPanel })))

/** En esta pantalla no hay campo de usuario: el error habla solo de la contraseña actual. */
function reauthError(t: TFunction, e: unknown): string {
  if (e instanceof ApiError && e.code === 'invalid_credentials') return t('account.password_wrong')
  return errorText(t, e)
}

function MfaPanel() {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const me = useMe().data
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [missing, setMissing] = useState(false)
  const { ref, request } = useFocusFirstInvalid()
  const setup = useMutation({
    mutationFn: () => mfaSetup(password),
    onSuccess: () => setPassword(''),
    onError: () => request(),
  })
  const enable = useMutation({
    mutationFn: () => mfaEnable(code.trim()),
    onSuccess: () => {
      setCode('')
      setup.reset()
      void qc.invalidateQueries({ queryKey: ME_KEY })
    },
  })
  const startSetup = (e: FormEvent) => {
    e.preventDefault()
    setup.reset()
    if (!password) {
      setMissing(true)
      request()
      return
    }
    setMissing(false)
    setup.mutate()
  }
  const passwordError = missing ? t('account.password_required') : setup.error instanceof ApiError && setup.error.code === 'invalid_credentials' ? t('account.password_wrong') : undefined
  const submit = (e: FormEvent) => {
    e.preventDefault()
    enable.mutate()
  }
  return (
    <Panel title={t('account.mfa_title')}>
      {me?.mfa_enabled ? (
        <Alert kind="ok">{t('account.mfa_on')}</Alert>
      ) : (
        <div className="flex flex-col gap-s3">
          <p className="text-ink-2">{t('account.mfa_help')}</p>
          {!setup.data && (
            <form ref={ref} onSubmit={startSetup} noValidate className="flex max-w-md flex-col gap-s3">
              <TextInput
                label={t('account.mfa_password')}
                hint={t('account.mfa_password_help')}
                type="password"
                value={password}
                error={passwordError}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                required
              />
              {setup.error && !passwordError ? <Alert>{errorText(t, setup.error)}</Alert> : null}
              <div>
                <Button type="submit" variant="primary" loading={setup.isPending}>
                  {t('account.mfa_start')}
                </Button>
              </div>
            </form>
          )}
          {setup.data && (
            <form onSubmit={submit} className="flex flex-col gap-s3">
              <div>
                <p className="text-13 font-medium">{t('account.mfa_secret')}</p>
                <code className="block break-all rounded-sm border border-line bg-panel-2 px-s2 py-s1 font-mono">{setup.data.secret}</code>
              </div>
              <div>
                <p className="text-13 font-medium">{t('account.mfa_uri')}</p>
                <code className="block break-all rounded-sm border border-line bg-panel-2 px-s2 py-s1 font-mono text-13">{setup.data.otpauth_uri}</code>
              </div>
              {/* El formulario de la contraseña desaparece: el foco pasa al campo del código. */}
              <TextInput
                label={t('account.mfa_code')}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                inputMode="numeric"
                autoComplete="one-time-code"
                required
                autoFocus
                className="font-mono"
              />
              {enable.error ? <Alert>{errorText(t, enable.error)}</Alert> : null}
              <div>
                <Button type="submit" variant="primary" loading={enable.isPending}>
                  {t('account.mfa_enable')}
                </Button>
              </div>
            </form>
          )}
        </div>
      )}
    </Panel>
  )
}

function PasswordPanel() {
  const { t } = useTranslation()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [err, setErr] = useState<string | undefined>()
  const { ref, request } = useFocusFirstInvalid()
  const change = useMutation({
    mutationFn: () => changePassword({ current_password: current, new_password: next }),
    onSuccess: () => {
      setCurrent('')
      setNext('')
    },
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    change.reset()
    if (next.length < 12) {
      setErr(t('account.password_short'))
      request()
      return
    }
    setErr(undefined)
    change.mutate()
  }
  return (
    <Panel title={t('account.password_title')}>
      <form ref={ref} onSubmit={submit} noValidate className="flex max-w-md flex-col gap-s3">
        <TextInput label={t('account.current_password')} type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" required />
        <TextInput
          label={t('account.new_password')}
          hint={t('account.password_hint')}
          type="password"
          value={next}
          error={err}
          onChange={(e) => setNext(e.target.value)}
          autoComplete="new-password"
          required
        />
        {change.error ? <Alert>{reauthError(t, change.error)}</Alert> : null}
        {change.isSuccess ? <Alert kind="ok">{t('account.password_changed')}</Alert> : null}
        <div>
          <Button type="submit" variant="primary" loading={change.isPending}>
            {t('account.password_change')}
          </Button>
        </div>
      </form>
    </Panel>
  )
}

export function AccountPage() {
  const { t } = useTranslation()
  const me = useMe().data
  return (
    <Page title={t('account.title')}>
      <p className="mb-s4 text-ink-2">
        {t('account.signed_as')} <span className="font-mono text-ink">{me?.username}</span>
      </p>
      <MfaPanel />
      <PasswordPanel />
      <ApiKeysPanel scope="user" />
      <Suspense fallback={null}>
        <AgentTokensPanel />
      </Suspense>
    </Page>
  )
}
