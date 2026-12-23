import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ExternalLink } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Badge } from '@/ui/Badge'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { TextInput } from '@/ui/Field'
import { Panel, TableWrap, td, th } from '@/ui/Page'
import { errorText } from '@/lib/errors'
import { checkKey, listOrgKeySources, putKey, safeHttps } from './transformsApi'
import type { KeyCheckResult, KeySource } from './transformsApi'

const QK = ['admin-key-sources']
const COLOR: Record<KeyCheckResult, string> = {
  valid: 'var(--ok)',
  rejected: 'var(--err)',
  quota: 'var(--warn)',
  unreachable: 'var(--warn)',
  unknown: 'var(--ink-2)',
}

/** Asistente de claves (F6b-2, D4): dónde se consigue cada clave, comprobarla y guardarla. */
export function KeyAssistantPanel() {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const rows = useQuery({ queryKey: QK, queryFn: listOrgKeySources })
  const [results, setResults] = useState<Record<string, KeyCheckResult>>({})
  const [open, setOpen] = useState<KeySource | null>(null)
  const [announce, setAnnounce] = useState('')
  const show = (sid: string, res: KeyCheckResult) => {
    setResults((m) => ({ ...m, [sid]: res }))
    setAnnounce(
      t('admin.transforms.assistant.announce', {
        source: sid,
        result: t(`admin.transforms.assistant.result_${res}`),
      }),
    )
  }
  const recheck = useMutation({
    mutationFn: (s: string) => checkKey(s),
    onMutate: (sid) =>
      setResults((m) => {
        const next = { ...m }
        delete next[sid]
        return next
      }),
    onSuccess: (r) => show(r.source_id, r.result),
  })
  const list = Array.isArray(rows.data) ? rows.data : null
  return (
    <Panel title={t('admin.transforms.assistant.title')}>
      <p className="mb-s3 text-13 text-ink-2">{t('admin.transforms.assistant.intro')}</p>
      <p role="status" className="sr-only">
        {announce}
      </p>
      {rows.isLoading && (
        <p role="status" aria-busy="true" className="text-14 text-ink-2">
          {t('admin.transforms.assistant.loading')}
        </p>
      )}
      {rows.isError && (
        <Alert>
          <p>{errorText(t, rows.error)}</p>
          <Button variant="secondary" className="mt-s2" onClick={() => void rows.refetch()}>
            {t('admin.transforms.assistant.retry')}
          </Button>
        </Alert>
      )}
      {recheck.error ? (
        <Alert className="mb-s3">
          {recheck.variables}: {errorText(t, recheck.error)}
        </Alert>
      ) : null}
      {list && list.length === 0 && <p className="text-14 text-ink-2">{t('admin.transforms.assistant.empty')}</p>}
      {list && list.length > 0 && (
        <TableWrap label={t('admin.transforms.assistant.title')} cards>
          <thead>
            <tr>
              <th className={th}>{t('admin.transforms.source')}</th>
              <th className={th}>{t('admin.transforms.assistant.package')}</th>
              <th className={th}>{t('admin.transforms.assistant.state')}</th>
              <th className={th}>
                <span className="sr-only">{t('admin.transforms.actions')}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {list.map((s) => {
              const res = results[s.source_id]
              const href = safeHttps(s.key_url ?? s.signup_url ?? s.docs_url)
              return (
                <tr key={`${s.package}.${s.source_id}`}>
                  <td className={`${td} font-mono`} data-label={t('admin.transforms.source')}>
                    {s.source_id}
                  </td>
                  <td className={td} data-label={t('admin.transforms.assistant.package')}>
                    {s.package_name} {!s.package_enabled && <span className="block text-12 text-ink-2">{t('admin.transforms.assistant.package_off')}</span>}
                  </td>
                  <td className={td} data-label={t('admin.transforms.assistant.state')}>
                    <span className="flex flex-wrap gap-s1">
                      <Badge color={s.configured ? 'var(--ok)' : 'var(--ink-2)'}>
                        {t(s.configured ? 'admin.transforms.assistant.configured' : 'admin.transforms.assistant.missing')}
                      </Badge>
                      {res && <Badge color={COLOR[res]}>{t(`admin.transforms.assistant.result_${res}`)}</Badge>}
                    </span>
                  </td>
                  <td className={td} data-label={t('admin.transforms.actions')}>
                    <span className="flex flex-wrap gap-s2">
                      {href && (
                        <a
                          href={href}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex min-h-[44px] items-center gap-s1 rounded-sm text-14 text-accent underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent pointer-fine:min-h-8"
                        >
                          {t('admin.transforms.assistant.get_key')}
                          <ExternalLink aria-hidden className="h-4 w-4" />{' '}
                          <span className="sr-only">
                            {s.source_id} {t('admin.transforms.assistant.new_tab')}
                          </span>
                        </a>
                      )}
                      {s.configured && s.checkable && (
                        <Button
                          variant="secondary"
                          loading={recheck.isPending && recheck.variables === s.source_id}
                          onClick={() => recheck.mutate(s.source_id)}
                        >
                          {t('admin.transforms.assistant.check_saved')} <span className="sr-only">{s.source_id}</span>
                        </Button>
                      )}
                      <Button variant={s.configured ? 'ghost' : 'primary'} onClick={() => setOpen(s)}>
                        {t(s.configured ? 'admin.transforms.assistant.replace' : 'admin.transforms.assistant.add')}{' '}
                        <span className="sr-only">{s.source_id}</span>
                      </Button>
                    </span>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </TableWrap>
      )}
      <KeyDialog
        source={open}
        onClose={() => setOpen(null)}
        onSaved={(sid, res) => {
          if (res) setResults((m) => ({ ...m, [sid]: res }))
          setAnnounce(t('admin.transforms.assistant.saved', { source: sid }))
          setOpen(null)
          void qc.invalidateQueries({ queryKey: QK })
          void qc.invalidateQueries({ queryKey: ['api-keys', 'org'] })
        }}
      />
    </Panel>
  )
}

function KeyDialog({
  source,
  onClose,
  onSaved,
}: {
  source: KeySource | null
  onClose: () => void
  onSaved: (source: string, result: KeyCheckResult | null) => void
}) {
  const { t } = useTranslation()
  const [secret, setSecret] = useState('')
  const [result, setResult] = useState<KeyCheckResult | null>(null)
  const [missing, setMissing] = useState(false)
  const check = useMutation({
    mutationFn: () => checkKey(source!.source_id, secret),
    onSuccess: (r) => setResult(r.result),
  })
  const save = useMutation({
    mutationFn: () => putKey('org', { source_id: source!.source_id, secret }),
    onSuccess: () => {
      const sid = source!.source_id
      const res = result
      reset()
      onSaved(sid, res)
    },
  })
  function reset() {
    setSecret('')
    setResult(null)
    setMissing(false)
    check.reset()
    save.reset()
  }
  const close = () => {
    reset()
    onClose()
  }
  const sid = source?.source_id ?? ''
  const hintId = `key-save-hint-${sid}`
  // Sin poder comprobar (error de la petición), se puede guardar igual que con «Sin confirmar».
  const mustCheck = source?.checkable === true && result === null && !check.isError
  const blockedHint = result === 'rejected' ? 'cannot_save' : mustCheck ? 'check_first' : null
  const trySave = () => {
    if (blockedHint) return
    if (secret.trim()) save.mutate()
    else setMissing(true)
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!secret.trim()) return setMissing(true)
    if (source?.checkable) check.mutate()
    else trySave()
  }
  return (
    <Dialog open={source !== null} title={t('admin.transforms.assistant.dialog_title', { source: sid })} onClose={close}>
      <form onSubmit={submit} noValidate className="flex flex-col gap-s3">
        {(source?.license || source?.quota) && (
          <div className="max-h-[30dvh] overflow-y-auto break-words text-13 text-ink-2">
            {source.license && <p>{t('admin.transforms.assistant.license', { text: source.license })}</p>}
            {source.quota && <p>{t('admin.transforms.assistant.quota', { text: source.quota })}</p>}
          </div>
        )}
        <TextInput
          label={t('admin.transforms.keys.secret')}
          hint={t('admin.transforms.keys.secret_hint')}
          error={missing ? t('admin.transforms.keys.secret_required') : undefined}
          type="password"
          autoComplete="new-password"
          maxLength={512}
          value={secret}
          onChange={(e) => {
            setSecret(e.target.value)
            setResult(null)
            setMissing(false)
            check.reset()
          }}
        />
        {source?.checkable && source.check_cost === 'quota' && <p className="text-13 text-ink-2">{t('admin.transforms.assistant.costs_quota')}</p>}
        {!source?.checkable && <p className="text-13 text-ink-2">{t('admin.transforms.assistant.no_check')}</p>}
        <p role="status" className="text-14">
          {result ? t(`admin.transforms.assistant.verdict_${result}`) : ''}
        </p>
        {blockedHint && (
          <p id={hintId} className="text-13 text-ink-2">
            {t(`admin.transforms.assistant.${blockedHint}`)}
          </p>
        )}
        {check.error ? <Alert>{errorText(t, check.error)}</Alert> : null}
        {save.error ? <Alert>{errorText(t, save.error)}</Alert> : null}
        <div className="flex flex-wrap justify-end gap-s2">
          <Button variant="ghost" onClick={close}>
            {t('admin.transforms.cancel')}
          </Button>
          {source?.checkable && (
            <Button type="submit" variant="secondary" loading={check.isPending}>
              {t('admin.transforms.assistant.check')}
            </Button>
          )}
          <Button
            variant="primary"
            aria-disabled={blockedHint !== null || undefined}
            aria-describedby={blockedHint ? hintId : undefined}
            loading={save.isPending}
            onClick={trySave}
          >
            {t('admin.transforms.assistant.save')}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
