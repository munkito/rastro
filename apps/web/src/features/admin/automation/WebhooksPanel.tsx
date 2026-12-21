import '@/features/machines/automationTexts'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Panel, TableWrap, td, th } from '@/ui/Page'
import { ApiError } from '@/lib/api'
import { Switch } from '../Switch'
import { deleteWebhook, listWebhooks, patchWebhook, testWebhook, WEBHOOKS_KEY } from './api'
import type { Webhook } from './api'
import { WebhookCreateDialog } from './WebhookCreateDialog'
import { WebhookRotateDialog } from './WebhookRotateDialog'

type Modal = { kind: 'create' } | { kind: 'rotate' | 'delete'; hook: Webhook }
type Result = { name: string; ok: boolean; status: number | null; error: string | null }

const errCode = (e: unknown) => (e instanceof ApiError ? e.code : 'unknown')

/** Pestaña «Webhooks» (DESIGN_SYSTEM §17.2): alta con el secreto mostrado una vez, probar, rotar y borrar. */
export function WebhooksPanel() {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const list = useQuery({ queryKey: WEBHOOKS_KEY, queryFn: listWebhooks })
  const [modal, setModal] = useState<Modal | null>(null)
  const [saved, setSaved] = useState<string | null>(null)
  const [result, setResult] = useState<Result | null>(null)
  const refresh = () => void qc.invalidateQueries({ queryKey: WEBHOOKS_KEY })
  const toggle = useMutation({ mutationFn: (v: { id: string; on: boolean }) => patchWebhook(v.id, { enabled: v.on }), onSettled: refresh })
  const test = useMutation({
    mutationFn: async (h: Webhook) => ({ name: h.name, ...(await testWebhook(h.id)) }),
    onSuccess: (r) => setResult(r),
    onSettled: refresh,
  })
  const remove = useMutation({
    mutationFn: (id: string) => deleteWebhook(id),
    onSuccess: () => {
      setModal(null)
      refresh()
    },
  })
  const hooks = Array.isArray(list.data) ? list.data : null
  const fmt = (iso: string) => new Date(iso).toLocaleString(i18n.language)
  const failure = toggle.error ?? test.error
  return (
    <Panel
      title={t('automation.webhooks.title')}
      actions={
        <Button variant="primary" onClick={() => (setSaved(null), setModal({ kind: 'create' }))}>
          <Plus size={16} strokeWidth={1.75} aria-hidden />
          {t('automation.webhooks.add')}
        </Button>
      }
    >
      <p className="mb-s3 text-14 text-ink-2">{t('automation.webhooks.intro')}</p>
      {saved && (
        <Alert kind="ok" className="mb-s3">
          {t('automation.webhooks.saved', { name: saved })}
        </Alert>
      )}
      {result && (
        <Alert kind={result.ok ? 'ok' : 'error'} className="mb-s3">
          {result.ok ? t('automation.webhooks.test_ok', { name: result.name, status: result.status ?? '' }) : t('automation.webhooks.test_failed', { name: result.name, reason: result.error ?? result.status ?? t('automation.errors.unknown') })}
        </Alert>
      )}
      {failure ? <Alert className="mb-s3">{t(`automation.errors.${errCode(failure)}`, { defaultValue: t('automation.errors.unknown') })}</Alert> : null}
      {list.isLoading && <p role="status" className="text-14 text-ink-2">{t('common.loading')}</p>}
      {list.isError && (
        <Alert className="mb-s3">
          <p>{t('automation.webhooks.load_error')}</p>
          <Button variant="secondary" className="mt-s2" onClick={() => void list.refetch()}>
            {t('automation.retry')}
          </Button>
        </Alert>
      )}
      {hooks && hooks.length === 0 && <p className="text-14 text-ink-2">{t('automation.webhooks.empty')}</p>}
      {hooks && hooks.length > 0 && (
        <TableWrap label={t('automation.webhooks.title')} cards>
          <thead>
            <tr>
              <th className={th}>{t('automation.webhooks.name')}</th>
              <th className={th}>{t('automation.webhooks.url')}</th>
              <th className={th}>{t('automation.webhooks.col_enabled')}</th>
              <th className={th}>{t('automation.webhooks.col_last')}</th>
              <th className={th}>
                <span className="sr-only">{t('automation.webhooks.col_actions')}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {hooks.map((h) => (
              <tr key={h.id}>
                <td className={`${td} font-medium`} data-label={t('automation.webhooks.name')}>
                  {h.name}
                </td>
                <td className={`${td} break-all font-mono text-13`} data-label={t('automation.webhooks.url')}>
                  {h.url}
                </td>
                <td className={td} data-label={t('automation.webhooks.col_enabled')}>
                  <Switch label={t('automation.webhooks.switch', { name: h.name })} hideLabel showState checked={h.enabled} busy={toggle.isPending && toggle.variables?.id === h.id} onChange={(on) => toggle.mutate({ id: h.id, on })} />
                </td>
                <td className={`${td} text-13`} data-label={t('automation.webhooks.col_last')}>
                  {h.last_at ? (
                    <>
                      <span className={h.last_error || (h.last_status ?? 200) >= 400 ? 'text-err' : 'text-ok'}>
                        {h.last_error || (h.last_status ?? 200) >= 400 ? t('automation.webhooks.last_failed') : t('automation.webhooks.last_ok')}
                        {h.last_status ? ` · ${h.last_status}` : ''}
                      </span>
                      <span className="block text-ink-2">{fmt(h.last_at)}</span>
                      {h.last_error && <span className="block break-words text-ink-2">{h.last_error}</span>}
                    </>
                  ) : (
                    t('automation.webhooks.never')
                  )}
                </td>
                <td className={td}>
                  <div className="flex flex-wrap gap-s1">
                    <Button variant="secondary" loading={test.isPending && test.variables?.id === h.id} onClick={() => (setResult(null), test.mutate(h))}>
                      {t('automation.webhooks.test')}
                      <span className="sr-only"> {h.name}</span>
                    </Button>
                    <Button variant="secondary" onClick={() => setModal({ kind: 'rotate', hook: h })}>
                      {t('automation.webhooks.rotate')}
                      <span className="sr-only"> {h.name}</span>
                    </Button>
                    <Button variant="secondary" className="text-err" onClick={() => (remove.reset(), setModal({ kind: 'delete', hook: h }))}>
                      {t('automation.webhooks.delete')}
                      <span className="sr-only"> {h.name}</span>
                    </Button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}
      {modal?.kind === 'create' && <WebhookCreateDialog onClose={() => setModal(null)} onCreated={setSaved} />}
      {modal?.kind === 'rotate' && <WebhookRotateDialog hook={modal.hook} onClose={() => setModal(null)} />}
      <Dialog open={modal?.kind === 'delete'} title={t('automation.webhooks.delete_title')} onClose={() => setModal(null)}>
        <p className="mb-s3 text-14">{t('automation.webhooks.delete_text', { name: modal?.kind === 'delete' ? modal.hook.name : '' })}</p>
        {remove.error ? <Alert className="mb-s3">{t(`automation.errors.${errCode(remove.error)}`, { defaultValue: t('automation.errors.unknown') })}</Alert> : null}
        <div className="flex justify-end gap-s2">
          <Button variant="ghost" onClick={() => setModal(null)}>
            {t('common.cancel')}
          </Button>
          <Button variant="danger" loading={remove.isPending} onClick={() => modal?.kind === 'delete' && remove.mutate(modal.hook.id)}>
            {t('automation.webhooks.delete')}
          </Button>
        </div>
      </Dialog>
    </Panel>
  )
}
