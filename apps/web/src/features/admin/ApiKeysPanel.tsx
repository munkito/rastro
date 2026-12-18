import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { SelectInput, TextInput } from '@/ui/Field'
import { Panel, TableWrap, td, th } from '@/ui/Page'
import { errorText } from '@/lib/errors'
import { useFocusFirstInvalid } from '@/lib/useFocusInvalid'
import { MAX_QUOTA, intOrNull } from './TransformSettingsForm'
import { deleteKey, listKeySources, listKeys, putKey } from './transformsApi'
import type { KeyScope } from './transformsApi'

/** Claves de API de la organización (admin) o del propio usuario. El secreto nunca se muestra. */
export function ApiKeysPanel({ scope }: { scope: KeyScope }) {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const ns = scope === 'org' ? 'admin.transforms.keys' : 'account.api_keys'
  const qk = ['api-keys', scope]
  const rows = useQuery({ queryKey: qk, queryFn: () => listKeys(scope) })
  const sources = useQuery({
    queryKey: ['api-key-sources'],
    queryFn: listKeySources,
  })
  const [source, setSource] = useState('')
  const [secret, setSecret] = useState('')
  const [daily, setDaily] = useState('')
  const [monthly, setMonthly] = useState('')
  const [missing, setMissing] = useState<{
    source?: string
    secret?: string
    daily?: string
    monthly?: string
  }>({})
  const wrapRef = useRef<HTMLDivElement>(null)
  const { ref, request } = useFocusFirstInvalid()
  const [toDelete, setToDelete] = useState<string | null>(null)

  const save = useMutation({
    mutationFn: () =>
      putKey(scope, {
        source_id: source,
        secret,
        ...(scope === 'org'
          ? {
              daily_quota: intOrNull(daily, 1, MAX_QUOTA) as number | null,
              monthly_quota: intOrNull(monthly, 1, MAX_QUOTA) as number | null,
            }
          : {}),
      }),
    onSuccess: () => {
      setSecret('')
      setDaily('')
      setMonthly('')
      void qc.invalidateQueries({ queryKey: qk })
    },
  })
  const remove = useMutation({
    mutationFn: (s: string) => deleteKey(scope, s),
    onSuccess: () => {
      setToDelete(null)
      void qc.invalidateQueries({ queryKey: qk })
      // El diálogo devuelve el foco a un botón que ya no existe: lo llevamos al título.
      setTimeout(() => {
        const h = wrapRef.current?.querySelector('h2')
        h?.setAttribute('tabindex', '-1')
        h?.focus()
      }, 0)
    },
  })

  /** Al volver a editar desaparece el aviso «Clave guardada». */
  const edit = (set: (v: string) => void, v: string) => {
    if (save.isSuccess) save.reset()
    set(v)
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    save.reset()
    const found: typeof missing = {}
    if (!source) found.source = t(`${ns}.source_required`)
    if (!secret) found.secret = t(`${ns}.secret_required`)
    if (scope === 'org') {
      const range = t('admin.transforms.range_quota', { max: MAX_QUOTA })
      if (intOrNull(daily, 1, MAX_QUOTA) === 'bad') found.daily = range
      if (intOrNull(monthly, 1, MAX_QUOTA) === 'bad') found.monthly = range
    }
    setMissing(found)
    if (Object.keys(found).length > 0) request()
    else save.mutate()
  }
  const loaded = Array.isArray(rows.data) ? rows.data : null
  const shown = (loaded ?? []).filter((k) => k.scope === scope)
  const fmt = (iso: string) => new Date(iso).toLocaleDateString(i18n.language)

  return (
    <div ref={wrapRef}>
      <Panel title={t(`${ns}.title`)}>
        <p className="mb-s3 text-13 text-ink-2">{t(`${ns}.intro`)}</p>
        <form ref={ref} onSubmit={submit} noValidate className="mb-s4 grid gap-s3 sm:grid-cols-2">
          <SelectInput label={t(`${ns}.source`)} value={source} error={missing.source} onChange={(e) => edit(setSource, e.target.value)}>
            <option value="">{t(`${ns}.choose_source`)}</option>
            {(Array.isArray(sources.data) ? sources.data : []).map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </SelectInput>
          <TextInput
            label={t(`${ns}.secret`)}
            hint={t(`${ns}.secret_hint`)}
            error={missing.secret}
            type="password"
            autoComplete="new-password"
            maxLength={4096}
            value={secret}
            onChange={(e) => edit(setSecret, e.target.value)}
          />
          {scope === 'org' && (
            <>
              <TextInput
                label={t('admin.transforms.keys.daily_quota')}
                hint={t('admin.transforms.quota_hint')}
                error={missing.daily}
                type="number"
                value={daily}
                onChange={(e) => edit(setDaily, e.target.value)}
              />
              <TextInput
                label={t('admin.transforms.keys.monthly_quota')}
                hint={t('admin.transforms.quota_hint')}
                error={missing.monthly}
                type="number"
                value={monthly}
                onChange={(e) => edit(setMonthly, e.target.value)}
              />
            </>
          )}
          {save.error ? <Alert className="sm:col-span-2">{errorText(t, save.error)}</Alert> : null}
          {save.isSuccess ? (
            <Alert kind="ok" className="sm:col-span-2">
              {t(`${ns}.saved`)}
            </Alert>
          ) : null}
          <div>
            <Button type="submit" variant="primary" loading={save.isPending}>
              {t(`${ns}.save`)}
            </Button>
          </div>
        </form>
        {rows.isError && <Alert>{errorText(t, rows.error)}</Alert>}
        {loaded && shown.length === 0 && <p className="text-14 text-ink-2">{t(`${ns}.empty`)}</p>}
        {shown.length > 0 && (
          <TableWrap label={t(`${ns}.title`)}>
            <thead>
              <tr>
                <th className={th}>{t(`${ns}.source`)}</th>
                {scope === 'org' && <th className={th}>{t(`${ns}.scope`)}</th>}
                {scope === 'org' && <th className={th}>{t(`${ns}.quotas`)}</th>}
                <th className={th}>{t(`${ns}.created`)}</th>
                <th className={th}>
                  <span className="sr-only">{t(`${ns}.actions`)}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {shown.map((k) => (
                <tr key={k.id}>
                  <td className={`${td} font-mono`}>{k.source_id}</td>
                  {scope === 'org' && <td className={td}>{t(`${ns}.scope_${k.scope}`)}</td>}
                  {scope === 'org' && (
                    <td className={td}>
                      {t('admin.transforms.keys.quota_value', {
                        daily: k.daily_quota ?? t('admin.transforms.keys.no_limit'),
                        monthly: k.monthly_quota ?? t('admin.transforms.keys.no_limit'),
                      })}
                    </td>
                  )}
                  <td className={td}>{fmt(k.created_at)}</td>
                  <td className={td}>
                    <Button variant="secondary" onClick={() => setToDelete(k.source_id)}>
                      {t(`${ns}.delete`)}
                      <span className="sr-only"> {k.source_id}</span>
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        )}
        <Dialog open={toDelete !== null} title={t(`${ns}.delete_title`)} onClose={() => setToDelete(null)}>
          <p className="mb-s4 text-14">{t(`${ns}.delete_confirm`, { source: toDelete })}</p>
          {remove.error ? <Alert className="mb-s3">{errorText(t, remove.error)}</Alert> : null}
          <div className="flex justify-end gap-s2">
            <Button variant="ghost" onClick={() => setToDelete(null)}>
              {t('admin.transforms.cancel')}
            </Button>
            <Button variant="danger" loading={remove.isPending} onClick={() => toDelete && remove.mutate(toDelete)}>
              {t(`${ns}.delete_action`)}
            </Button>
          </div>
        </Dialog>
      </Panel>
    </div>
  )
}
