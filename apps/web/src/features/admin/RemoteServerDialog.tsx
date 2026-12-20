import { useState } from 'react'
import type { FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Eye, EyeOff } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { SelectInput, TextInput } from '@/ui/Field'
import { ApiError } from '@/lib/api'
import { useAction } from '@/lib/useAction'
import { useFocusFirstInvalid } from '@/lib/useFocusInvalid'
import { createServer, patchServer, SERVERS_KEY } from './remoteApi'
import type { RemoteServer, ServerKind } from './remoteApi'
import { remoteErrorText } from './remoteErrors'

const NAME = /^[a-z0-9_]{1,32}$/
const TOKEN = /^[\x21-\x7e]{16,4096}$/

/** `http(s)` con host, sin usuario, contraseña, consulta ni fragmento y con 2.048 caracteres como mucho. */
export function urlProblem(v: string): 'required' | 'invalid' | null {
  if (!v.trim()) return 'required'
  try {
    const u = new URL(v)
    const ok = (u.protocol === 'http:' || u.protocol === 'https:') && u.hostname && !u.username && !u.password && !u.search && !u.hash && v.length <= 2048
    return ok ? null : 'invalid'
  } catch {
    return 'invalid'
  }
}

interface Props {
  /** `null`: alta. Un servidor: edición (URL, token nuevo y activación). */
  server: RemoteServer | null
  onClose: () => void
  /** Se llama con el servidor guardado, para decir qué hacer a continuación. */
  onSaved?: (saved: RemoteServer) => void
}

type Errors = Partial<Record<'name' | 'url' | 'token', string>>

/** Alta y edición de un servidor remoto. El token va a un campo de contraseña y no se guarda en ninguna caché. */
export function RemoteServerDialog({ server, onClose, onSaved }: Props) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const editing = server !== null
  const [name, setName] = useState('')
  const [kind, setKind] = useState<ServerKind>('rastro')
  const [url, setUrl] = useState(server?.url ?? '')
  const [token, setToken] = useState('')
  const [showToken, setShowToken] = useState(false)
  const [enabled, setEnabled] = useState(server?.enabled ?? true)
  const [errs, setErrs] = useState<Errors>({})
  const { ref, request } = useFocusFirstInvalid()
  const currentKind = server?.kind ?? kind
  const save = useAction(async () => {
    if (!server) return createServer({ name, kind, url: url.trim(), ...(token ? { token } : {}) })
    return patchServer(server.id, { url: url.trim(), enabled, ...(token ? { token } : {}) })
  })

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    save.reset()
    const found: Errors = {}
    if (!editing && !NAME.test(name)) found.name = t('remote.form.name_invalid')
    const up = urlProblem(url)
    if (up) found.url = t(`remote.form.url_${up}`)
    if (token ? !TOKEN.test(token) : !editing && currentKind === 'rastro') found.token = t(token ? 'remote.form.token_invalid' : 'remote.form.token_required')
    setErrs(found)
    if (Object.keys(found).length > 0) return request()
    const r = await save.run()
    if (r.ok) {
      setToken('')
      onSaved?.(r.value)
      void qc.invalidateQueries({ queryKey: SERVERS_KEY })
      onClose()
    }
  }

  // Errores del servidor, pegados al campo que nombran (el 422 no devuelve lo enviado).
  const err = save.error
  const serverErrs: Errors = {}
  let general: string | null = null
  if (err instanceof ApiError && err.code === 'name_taken') serverErrs.name = t('remote.errors.name_taken')
  else if (err instanceof ApiError && err.status === 422 && err.issues.length > 0) {
    for (const i of err.issues) if (i.field === 'name' || i.field === 'url' || i.field === 'token') serverErrs[i.field] = i.message ? `${t(`remote.form.${i.field}_invalid`)} (${i.message})` : t(`remote.form.${i.field}_invalid`)
    if (Object.keys(serverErrs).length === 0) general = remoteErrorText(t, err)
  } else if (err) general = remoteErrorText(t, err)
  const shown = { ...serverErrs, ...errs }

  return (
    <Dialog open title={t(editing ? 'remote.form.edit_title' : 'remote.form.create_title')} onClose={onClose}>
      <form ref={ref} onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-s3">
        {editing ? (
          <p className="text-14">
            <span className="text-13 text-ink-2">{t('remote.form.name')}: </span>
            <span className="font-mono">{server.name}</span>
          </p>
        ) : (
          <>
            <TextInput
              label={t('remote.form.name')}
              hint={t('remote.form.name_hint')}
              error={shown.name}
              required
              autoComplete="off"
              maxLength={32}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <SelectInput label={t('remote.form.kind')} hint={t('remote.form.kind_hint')} value={kind} onChange={(e) => setKind(e.target.value as ServerKind)}>
              <option value="rastro">{t('remote.kind.rastro')}</option>
              <option value="trx">{t('remote.kind.trx')}</option>
            </SelectInput>
          </>
        )}
        <TextInput
          label={t('remote.form.url')}
          hint={t('remote.form.url_hint')}
          error={shown.url}
          required
          type="url"
          autoComplete="off"
          spellCheck={false}
          className="font-mono"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
        />
        <TextInput
          label={editing ? t('remote.form.token_new') : t('remote.form.token')}
          hint={t(editing ? (server.has_token ? 'remote.form.token_keep' : 'remote.form.token_none') : currentKind === 'trx' ? 'remote.form.token_optional' : 'remote.form.token_hint')}
          error={shown.token}
          required={!editing && currentKind === 'rastro'}
          type={showToken ? 'text' : 'password'}
          autoComplete="new-password"
          spellCheck={false}
          maxLength={4096}
          value={token}
          onChange={(e) => setToken(e.target.value)}
        />
        <div>
          <Button variant="ghost" aria-pressed={showToken} disabled={!token} onClick={() => setShowToken((v) => !v)}>
            {showToken ? <EyeOff size={16} strokeWidth={1.75} aria-hidden /> : <Eye size={16} strokeWidth={1.75} aria-hidden />}
            {t(showToken ? 'remote.form.token_hide' : 'remote.form.token_show')}
          </Button>
        </div>
        {editing && (
          <label className="flex min-h-[44px] items-center gap-s2 text-14 pointer-fine:min-h-8">
            <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} className="h-4 w-4 accent-[var(--accent)]" />
            {t('remote.form.enabled')}
          </label>
        )}
        {general && <Alert>{general}</Alert>}
        <div className="flex justify-end gap-s2">
          <Button variant="ghost" onClick={onClose}>
            {t('remote.cancel')}
          </Button>
          <Button type="submit" variant="primary" loading={save.pending}>
            {t(editing ? 'remote.form.save' : 'remote.form.create')}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
