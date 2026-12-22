import './texts'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { ApiError } from '@/lib/api'
import { useAction } from '@/lib/useAction'
import { useFocusFirstInvalid } from '@/lib/useFocusInvalid'
import type { GlobalRole } from '@/lib/types'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { TextInput } from '@/ui/Field'
import { RadioGroup } from '@/ui/RadioGroup'
import { SecretView, useSecretExit } from '@/ui/SecretView'
import { useMe } from '@/features/auth/useAuth'
import { createToken, TOKENS_KEY } from './api'
import type { TokenScope } from './api'
import { ConnectHelp } from './ConnectHelp'
import { agentErrorText } from './format'

export const NAME_MAX = 64
const DAYS = [7, 30, 90] as const
/** Un `viewer` o un `auditor` solo pueden pedir lectura (docs/api/F7.md §1.2). */
export const readOnlyRole = (role: GlobalRole | undefined) => role === 'viewer' || role === 'auditor'
const hasControlChars = (s: string) => [...s].some((c) => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127)

function secretLabels(t: TFunction) {
  const k = 'agents.tokens.'
  return {
    once: t(`${k}secret_once`),
    field: t(`${k}secret`),
    copy: t(`${k}copy`),
    copied: t(`${k}copied`),
    copyFailed: t(`${k}copy_failed`),
    done: t(`${k}done`),
    exitQuestion: t(`${k}exit_question`),
    exitText: t(`${k}exit_text`),
    exitKeep: t(`${k}exit_keep`),
    exitClose: t(`${k}exit_close`),
  }
}

/**
 * Alta de un token personal (DESIGN_SYSTEM §18). La contraseña y el token viven solo en el estado de este
 * componente (`useAction`, sin la caché de mutaciones); al cerrar se borran y la lista se refresca sin ellos.
 */
export function CreateAgentTokenDialog({ role, onClose, onCreated }: { role: GlobalRole | undefined; onClose: () => void; onCreated: (name: string) => void }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const limited = readOnlyRole(role)
  const [name, setName] = useState('')
  const [scope, setScope] = useState<TokenScope>('read')
  const [days, setDays] = useState<7 | 30 | 90>(30)
  const [password, setPassword] = useState('')
  const [totp, setTotp] = useState('')
  const [asked, setAsked] = useState(false)
  const [shown, setShown] = useState(false)
  const [secret, setSecret] = useState<string | null>(null)
  const create = useAction(createToken)
  const { ref, request } = useFocusFirstInvalid()
  const code = create.error instanceof ApiError ? create.error.code : null
  useEffect(() => {
    if (code === 'mfa_required') setAsked(true)
  }, [code])
  const mfaOn = useMe().data?.mfa_enabled === true
  const needTotp = asked || mfaOn

  const nameErr = shown && (name.trim() === '' ? t('agents.tokens.name_required') : name.trim().length > NAME_MAX || hasControlChars(name) ? t('agents.tokens.name_long') : undefined)
  const pwErr = shown && password === '' ? t('agents.tokens.password_required') : code === 'invalid_credentials' ? t('agents.tokens.password_wrong') : undefined
  const totpErr = code === 'invalid_totp' ? t('agents.tokens.totp_invalid') : needTotp && shown && totp.trim() === '' && code !== 'mfa_required' ? t('agents.tokens.totp_required') : undefined
  // mfa_required no es un error: pide el código; los 403 de MFA no son pérdida de sesión.
  const own = code === 'invalid_credentials' || code === 'invalid_totp' || code === 'mfa_required'
  const alertCode = code && !own ? code : create.error && !code ? 'unknown' : null
  const alertText = code === 'rate_limited' && needTotp ? t('agents.tokens.totp_rate_limited') : agentErrorText(t, create.error)

  const finish = () => {
    setSecret(null)
    setPassword('')
    setTotp('')
    onClose()
  }
  const exit = useSecretExit(finish)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setShown(true)
    if (name.trim() === '' || name.trim().length > NAME_MAX || hasControlChars(name) || password === '' || (needTotp && totp.trim() === '')) {
      request()
      return
    }
    const body = { name: name.trim(), scope: limited ? ('read' as const) : scope, expires_in_days: days, current_password: password }
    const r = await create.run(needTotp ? { ...body, totp: totp.trim() } : body)
    if (!r.ok) {
      // El código vale una sola vez: se borra siempre; la contraseña se conserva para reintentar.
      setTotp('')
      request()
      return
    }
    setPassword('')
    setTotp('')
    setSecret(r.value.token)
    onCreated(r.value.name)
    void qc.invalidateQueries({ queryKey: TOKENS_KEY })
  }
  return (
    <Dialog open title={t(secret ? 'agents.tokens.shown_title' : 'agents.tokens.create_title')} onClose={secret ? exit.request : finish}>
      {secret ? (
        <SecretView secret={secret} exit={exit} labels={secretLabels(t)}>
          <ConnectHelp token={secret} />
        </SecretView>
      ) : (
        <form ref={ref} onSubmit={(e) => void submit(e)} className="flex flex-col gap-s3" noValidate>
          <TextInput label={t('agents.tokens.name')} hint={t('agents.tokens.name_hint')} value={name} onChange={(e) => setName(e.target.value)} error={nameErr || undefined} maxLength={NAME_MAX} required autoComplete="off" />
          <RadioGroup<TokenScope>
            legend={t('agents.tokens.scope')}
            name="agent-token-scope"
            value={limited ? 'read' : scope}
            onChange={setScope}
            describedBy={limited ? 'agent-scope-limited' : undefined}
            options={[
              { v: 'read', label: <><span className="font-medium">{t('agents.tokens.scope_read')}</span><span className="block text-13 text-ink-2">{t('agents.tokens.scope_read_hint')}</span></> },
              { v: 'read_write', disabled: limited, label: <><span className="font-medium">{t('agents.tokens.scope_read_write')}</span><span className="block text-13 text-ink-2">{t('agents.tokens.scope_rw_hint')}</span></> },
            ]}
          />
          {limited && (
            <p id="agent-scope-limited" className="text-13 text-ink-2">
              {t('agents.tokens.scope_limited')}
            </p>
          )}
          <RadioGroup<'7' | '30' | '90'>
            legend={t('agents.tokens.expiry')}
            name="agent-token-days"
            value={String(days) as '7' | '30' | '90'}
            onChange={(v) => setDays(Number(v) as 7 | 30 | 90)}
            inline
            options={DAYS.map((d) => ({ v: String(d) as '7' | '30' | '90', label: t('agents.tokens.days', { count: d }) }))}
          />
          <TextInput
            label={t('agents.tokens.password')}
            hint={t('agents.tokens.password_hint')}
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={pwErr || undefined}
            autoComplete="current-password"
            required
          />
          {needTotp && (
            <TextInput
              label={t('agents.tokens.totp')}
              hint={t(asked && !totpErr ? 'agents.tokens.totp_asked' : 'agents.tokens.totp_hint')}
              value={totp}
              onChange={(e) => setTotp(e.target.value)}
              error={totpErr}
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={16}
              autoFocus={asked}
              required
              className="font-mono"
            />
          )}
          <Alert kind="info">
            {t('agents.tokens.leak_warning')} {t('agents.tokens.case_scope')}
          </Alert>
          {alertCode && <Alert>{alertText}</Alert>}
          <div className="flex justify-end gap-s2">
            <Button onClick={finish}>{t('common.cancel')}</Button>
            <Button type="submit" variant="primary" loading={create.pending}>
              {t('agents.tokens.create')}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  )
}
