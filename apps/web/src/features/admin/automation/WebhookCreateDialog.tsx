import '@/features/machines/automationTexts'
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ApiError } from '@/lib/api'
import { useAction } from '@/lib/useAction'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { TextInput } from '@/ui/Field'
import { createWebhook, WEBHOOKS_KEY } from './api'
import { WebhookSecret, useSecretExit } from './WebhookSecret'

/** Largo máximo del nombre de un webhook (docs/api/F5.md §6.2: 1-64 caracteres). */
export const NAME_MAX = 64

/** Una URL http(s) sin usuario ni contraseña, de 2.048 caracteres como mucho (la API lo vuelve a comprobar). */
export function urlProblem(raw: string): 'empty' | 'invalid_url' | null {
  const v = raw.trim()
  if (!v) return 'empty'
  if (v.length > 2048) return 'invalid_url'
  try {
    const u = new URL(v)
    return (u.protocol === 'http:' || u.protocol === 'https:') && !u.username && !u.password ? null : 'invalid_url'
  } catch {
    return 'invalid_url'
  }
}

/** Alta de un webhook. El secreto sale una sola vez, en la misma ventana, y no se guarda en ninguna caché. */
export function WebhookCreateDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (name: string) => void }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [shown, setShown] = useState(false)
  const [secret, setSecret] = useState<string | null>(null)
  const create = useAction(createWebhook)
  const code = create.error instanceof ApiError ? create.error.code : create.error ? 'unknown' : null
  const nameErr = shown && (name.trim() === '' ? t('automation.webhooks.name_required') : name.trim().length > NAME_MAX ? t('automation.webhooks.name_long') : code === 'name_taken' ? t('automation.errors.name_taken') : undefined)
  const urlErr = shown && (urlProblem(url) ? t(urlProblem(url) === 'empty' ? 'automation.webhooks.url_required' : 'automation.errors.invalid_url') : code === 'invalid_url' ? t('automation.errors.invalid_url') : undefined)

  const finish = () => {
    setSecret(null)
    onClose()
  }
  const exit = useSecretExit(finish)
  const submit = async () => {
    setShown(true)
    if (name.trim() === '' || name.trim().length > NAME_MAX || urlProblem(url)) return
    const r = await create.run({ name: name.trim(), url: url.trim() })
    if (!r.ok) return
    // el secreto solo se guarda en este estado; la lista se refresca sin él
    setSecret(r.value.secret)
    onCreated(r.value.name)
    void qc.invalidateQueries({ queryKey: WEBHOOKS_KEY })
  }
  return (
    <Dialog open title={t(secret ? 'automation.webhooks.created_title' : 'automation.webhooks.create_title')} onClose={secret ? exit.request : finish}>
      {secret ? (
        <WebhookSecret secret={secret} exit={exit} />
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            void submit()
          }}
          className="flex flex-col gap-s3"
          noValidate
        >
          <TextInput label={t('automation.webhooks.name')} value={name} onChange={(e) => setName(e.target.value)} error={nameErr || undefined} maxLength={NAME_MAX} required autoComplete="off" />
          <TextInput label={t('automation.webhooks.url')} hint={t('automation.webhooks.url_hint')} value={url} onChange={(e) => setUrl(e.target.value)} error={urlErr || undefined} type="url" inputMode="url" required autoComplete="off" spellCheck={false} />
          {code && code !== 'name_taken' && code !== 'invalid_url' && <Alert>{t(`automation.errors.${code}`, { defaultValue: t('automation.errors.unknown') })}</Alert>}
          <div className="flex justify-end gap-s2">
            <Button onClick={finish}>{t('common.cancel')}</Button>
            <Button type="submit" variant="primary" loading={create.pending}>
              {t('automation.webhooks.create')}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  )
}
