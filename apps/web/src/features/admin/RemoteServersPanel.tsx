import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { KeyRound, Plus, TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Badge } from '@/ui/Badge'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Panel, TableWrap, td, th } from '@/ui/Page'
import { useAction } from '@/lib/useAction'
import { Switch } from './Switch'
import { RemoteServerDialog } from './RemoteServerDialog'
import { ServerResultDialog } from './ServerResultDialog'
import type { ServerResult } from './ServerResultDialog'
import { TrxTransformsDialog } from './TrxTransformsDialog'
import { deleteServer, listServers, patchServer, readManifest, SERVERS_KEY, testServer } from './remoteApi'
import type { RemoteServer } from './remoteApi'
import { errorInfo, remoteErrorText } from './remoteErrors'

type Modal = { kind: 'create' } | { kind: 'edit' | 'trx' | 'delete'; server: RemoteServer }
type Busy = { id: string; kind: 'manifest' | 'test' }

/** Pestaña «Servidores remotos» de la administración (F6 · E6). El token nunca se muestra: solo si lo hay. */
export function RemoteServersPanel() {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const list = useQuery({ queryKey: SERVERS_KEY, queryFn: listServers })
  const [modal, setModal] = useState<Modal | null>(null)
  const [result, setResult] = useState<ServerResult | null>(null)
  const [busy, setBusy] = useState<Busy | null>(null)
  const [saved, setSaved] = useState<string | null>(null)
  const [focusTitle, setFocusTitle] = useState(false)
  const titleRef = useRef<HTMLHeadingElement>(null)
  const buttons = useRef(new Map<string, HTMLButtonElement>())
  const origin = useRef<string | null>(null)
  const refresh = () => void qc.invalidateQueries({ queryKey: SERVERS_KEY })

  // El foco vuelve al botón que lanzó la lectura o la prueba cuando acaba (con error) o se cierra el resultado.
  useEffect(() => {
    if (busy === null && result === null && origin.current) {
      buttons.current.get(origin.current)?.focus()
      origin.current = null
    }
  }, [busy, result])
  useEffect(() => {
    if (focusTitle) {
      titleRef.current?.focus()
      setFocusTitle(false)
    }
  }, [focusTitle])

  const toggle = useMutation({
    mutationFn: (v: { id: string; on: boolean }) => patchServer(v.id, { enabled: v.on }),
    onSettled: refresh,
  })
  const remove = useMutation({
    mutationFn: (id: string) => deleteServer(id),
    onSuccess: () => {
      setModal(null)
      refresh()
      setFocusTitle(true)
    },
  })
  const action = useAction(async (kind: 'manifest' | 'test', s: RemoteServer) => {
    setBusy({ id: s.id, kind })
    origin.current = `${s.id}:${kind}`
    try {
      const out = kind === 'manifest' ? await readManifest(s.id) : await testServer(s.id)
      setResult({ kind, name: s.name, data: out } as ServerResult)
    } finally {
      setBusy(null)
      refresh()
    }
  })
  const actionError = action.error ? errorInfo(action.error) : null
  const busyName = busy ? list.data?.find((s) => s.id === busy.id)?.name : undefined

  const servers = Array.isArray(list.data) ? list.data : null
  const fmt = (iso: string) => new Date(iso).toLocaleString(i18n.language)
  const afterSave = (s: RemoteServer) => setSaved(t(s.kind === 'trx' ? 'remote.saved_trx' : 'remote.saved_rastro', { name: s.name }))

  return (
    <div>
      <Panel
        title={t('remote.title')}
        titleRef={titleRef}
        actions={
          <Button variant="primary" onClick={() => { setSaved(null); setModal({ kind: 'create' }) }}>
            <Plus size={16} strokeWidth={1.75} aria-hidden />
            {t('remote.add')}
          </Button>
        }
      >
        <p className="mb-s3 text-14 text-ink-2">{t('remote.intro')}</p>
        <p role="status" className="mb-s3 text-14 text-ink-2 empty:hidden">
          {busy ? t(busy.kind === 'manifest' ? 'remote.reading' : 'remote.testing', { name: busyName ?? '' }) : null}
        </p>
        {saved && (
          <Alert kind="ok" className="mb-s3">
            {saved}
          </Alert>
        )}
        {list.isError && (
          <Alert className="mb-s3">
            <p>{remoteErrorText(t, list.error)}</p>
            <Button variant="secondary" className="mt-s2" onClick={() => void list.refetch()}>
              {t('remote.retry')}
            </Button>
          </Alert>
        )}
        {toggle.error ? <Alert className="mb-s3">{remoteErrorText(t, toggle.error)}</Alert> : null}
        {action.error ? (
          <Alert className="mb-s3">
            <p>{remoteErrorText(t, action.error)}</p>
            {actionError && actionError.info.length > 0 && (
              <details className="mt-s1 text-13">
                <summary className="cursor-pointer">{t('remote.details')}</summary>
                {actionError.info.map((i) => (
                  <p key={i}>{i}</p>
                ))}
              </details>
            )}
          </Alert>
        ) : null}
        {list.isLoading && (
          <p role="status" aria-busy="true" className="text-14 text-ink-2">
            {t('common.loading')}
          </p>
        )}
        {servers && servers.length === 0 && <p className="text-14 text-ink-2">{t('remote.empty')}</p>}
        {servers && servers.length > 0 && (
          <TableWrap label={t('remote.title')} cards>
            <thead>
              <tr>
                <th className={th}>{t('remote.col.name')}</th>
                <th className={th}>{t('remote.col.url')}</th>
                <th className={th}>{t('remote.col.enabled')}</th>
                <th className={th}>{t('remote.col.token')}</th>
                <th className={th}>{t('remote.col.transforms')}</th>
                <th className={th}>{t('remote.col.manifest')}</th>
                <th className={th}>
                  <span className="sr-only">{t('remote.col.actions')}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {servers.map((s) => (
                <ServerRow
                  key={s.id}
                  s={s}
                  fmt={fmt}
                  busy={busy?.id === s.id ? busy.kind : null}
                  anyBusy={busy !== null}
                  toggling={toggle.isPending && toggle.variables?.id === s.id}
                  buttons={buttons.current}
                  onToggle={(on) => toggle.mutate({ id: s.id, on })}
                  onRun={(kind) => void action.run(kind, s)}
                  onModal={(kind) => { remove.reset(); setModal({ kind, server: s }) }}
                />
              ))}
            </tbody>
          </TableWrap>
        )}
      </Panel>
      {modal?.kind === 'create' && <RemoteServerDialog server={null} onClose={() => setModal(null)} onSaved={afterSave} />}
      {modal?.kind === 'edit' && <RemoteServerDialog server={modal.server} onClose={() => setModal(null)} onSaved={afterSave} />}
      {modal?.kind === 'trx' && <TrxTransformsDialog server={modal.server} onClose={() => setModal(null)} />}
      {result && <ServerResultDialog result={result} onClose={() => setResult(null)} />}
      <Dialog open={modal?.kind === 'delete'} title={t('remote.delete.title')} onClose={() => setModal(null)}>
        <p className="mb-s3 text-14">{t('remote.delete.confirm', { name: modal?.kind === 'delete' ? modal.server.name : '' })}</p>
        {modal?.kind === 'delete' && modal.server.package && (
          <p className="mb-s3 text-14 text-warn">{t('remote.delete.from_package', { id: modal.server.package })}</p>
        )}
        {remove.error ? <Alert className="mb-s3">{remoteErrorText(t, remove.error)}</Alert> : null}
        <div className="flex justify-end gap-s2">
          <Button variant="ghost" onClick={() => setModal(null)}>
            {t('remote.cancel')}
          </Button>
          <Button variant="danger" loading={remove.isPending} onClick={() => modal?.kind === 'delete' && remove.mutate(modal.server.id)}>
            {t('remote.delete.action')}
          </Button>
        </div>
      </Dialog>
    </div>
  )
}

interface RowProps {
  s: RemoteServer
  fmt: (iso: string) => string
  /** Qué acción de esta fila está en curso. */
  busy: 'manifest' | 'test' | null
  /** Hay una lectura o prueba en curso en cualquier fila: las demás acciones quedan en `aria-disabled`. */
  anyBusy: boolean
  toggling: boolean
  buttons: Map<string, HTMLButtonElement>
  onToggle: (on: boolean) => void
  onRun: (kind: 'manifest' | 'test') => void
  onModal: (kind: 'edit' | 'trx' | 'delete') => void
}

function ServerRow({ s, fmt, busy, anyBusy, toggling, buttons, onToggle, onRun, onModal }: RowProps) {
  const { t } = useTranslation()
  const problems = (s.manifest_error ?? '').split('\n').filter((l) => l.trim())
  const btn = (key: string, onClick: () => void, extra = '') => {
    const loading = busy !== null && key === busy
    return (
      <Button
        key={key}
        variant="secondary"
        loading={loading}
        aria-disabled={(anyBusy && !loading) || undefined}
        className={extra}
        ref={(el) => {
          if (el) buttons.set(`${s.id}:${key}`, el)
          else buttons.delete(`${s.id}:${key}`)
        }}
        onClick={() => {
          if (!anyBusy) onClick()
        }}
      >
        {t(`remote.action.${key}`)}{' '}
        <span className="sr-only">{s.name}</span>
      </Button>
    )
  }
  return (
    <tr>
      <td className={td} data-label={t('remote.col.name')}>
        <div className="font-mono font-medium">{s.name}</div>
        <div className="mt-s1 flex flex-wrap gap-s1">
          <Badge>{t(`remote.kind.${s.kind}`)}</Badge>
          {s.package && <Badge>{t('remote.from_package', { id: s.package })}</Badge>}
        </div>
      </td>
      <td className={`${td} break-all font-mono text-13`} data-label={t('remote.col.url')}>
        {s.url}
      </td>
      <td className={td} data-label={t('remote.col.enabled')}>
        <Switch label={t('remote.switch', { name: s.name })} hideLabel showState checked={s.enabled} busy={toggling} onChange={onToggle} />
      </td>
      <td className={td} data-label={t('remote.col.token')}>
        <span className="inline-flex items-center gap-s1 text-13">
          <KeyRound size={16} strokeWidth={1.75} aria-hidden />
          {s.has_token ? t('remote.token_yes') : t('remote.token_no')}
        </span>
      </td>
      <td className={td} data-label={t('remote.col.transforms')}>
        {s.transforms.length}
      </td>
      <td className={td} data-label={t('remote.col.manifest')}>
        <div className="text-13">{s.manifest_read_at ? t('remote.read_at', { when: fmt(s.manifest_read_at) }) : t('remote.never_read')}</div>
        {problems.length > 0 && (
          <div className="mt-s1 text-13 text-warn">
            <p className="flex items-center gap-s1 font-medium">
              <TriangleAlert size={16} strokeWidth={1.75} aria-hidden />
              {t('remote.problems', { count: problems.length })}
            </p>
            <ul className="list-disc pl-s4 text-ink">
              {problems.map((p, i) => (
                <li key={i}>{p}</li>
              ))}
            </ul>
          </div>
        )}
      </td>
      <td className={td}>
        <div className="flex flex-wrap gap-s1">
          {s.kind === 'rastro' ? btn('manifest', () => onRun('manifest')) : btn('trx', () => onModal('trx'))}
          {btn('test', () => onRun('test'))}
          {btn('edit', () => onModal('edit'))}
          {btn('delete', () => onModal('delete'), 'text-err')}
        </div>
      </td>
    </tr>
  )
}
