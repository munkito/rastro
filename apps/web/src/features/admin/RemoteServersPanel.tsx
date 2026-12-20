import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { KeyRound, Plus, TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Panel, TableWrap, td, th } from '@/ui/Page'
import { Badge } from '@/ui/Badge'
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

/** Pestaña «Servidores remotos» de la administración (F6 · E6). El token nunca se muestra: solo si lo hay. */
export function RemoteServersPanel() {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const list = useQuery({ queryKey: SERVERS_KEY, queryFn: listServers })
  const [modal, setModal] = useState<Modal | null>(null)
  const [result, setResult] = useState<ServerResult | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  const refresh = () => void qc.invalidateQueries({ queryKey: SERVERS_KEY })

  const toggle = useMutation({
    mutationFn: (v: { id: string; on: boolean }) => patchServer(v.id, { enabled: v.on }),
    onSettled: refresh,
  })
  const remove = useMutation({
    mutationFn: (id: string) => deleteServer(id),
    onSuccess: () => {
      setModal(null)
      refresh()
      setTimeout(() => {
        const h = wrapRef.current?.querySelector('h2')
        h?.setAttribute('tabindex', '-1')
        h?.focus()
      }, 0)
    },
  })
  const action = useAction(async (kind: 'manifest' | 'test', s: RemoteServer) => {
    setBusyId(s.id)
    try {
      const out = kind === 'manifest' ? await readManifest(s.id) : await testServer(s.id)
      setResult({ kind, name: s.name, data: out } as ServerResult)
    } finally {
      setBusyId(null)
      refresh()
    }
  })
  const actionError = action.error ? errorInfo(action.error) : null

  const servers = Array.isArray(list.data) ? list.data : null
  const fmt = (iso: string) => new Date(iso).toLocaleString(i18n.language)

  return (
    <div ref={wrapRef}>
      <Panel
        title={t('remote.title')}
        actions={
          <Button variant="primary" onClick={() => setModal({ kind: 'create' })}>
            <Plus size={16} strokeWidth={1.75} aria-hidden />
            {t('remote.add')}
          </Button>
        }
      >
        <p className="mb-s3 text-13 text-ink-2">{t('remote.intro')}</p>
        {list.isError && <Alert>{remoteErrorText(t, list.error)}</Alert>}
        {toggle.error ? <Alert className="mb-s3">{remoteErrorText(t, toggle.error)}</Alert> : null}
        {action.error ? (
          <Alert className="mb-s3">
            {remoteErrorText(t, action.error)}
            {actionError?.info.map((i) => (
              <span key={i} className="block text-13">
                {i}
              </span>
            ))}
          </Alert>
        ) : null}
        {list.isLoading && (
          <p role="status" aria-busy="true" className="text-14 text-ink-2">
            {t('common.loading')}
          </p>
        )}
        {servers && servers.length === 0 && <p className="text-14 text-ink-2">{t('remote.empty')}</p>}
        {servers && servers.length > 0 && (
          <TableWrap label={t('remote.title')}>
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
                  busy={busyId === s.id || (toggle.isPending && toggle.variables?.id === s.id)}
                  onToggle={(on) => toggle.mutate({ id: s.id, on })}
                  onRun={(kind) => void action.run(kind, s)}
                  onModal={(kind) => setModal({ kind, server: s })}
                />
              ))}
            </tbody>
          </TableWrap>
        )}
      </Panel>
      {modal?.kind === 'create' && <RemoteServerDialog server={null} onClose={() => setModal(null)} />}
      {modal?.kind === 'edit' && <RemoteServerDialog server={modal.server} onClose={() => setModal(null)} />}
      {modal?.kind === 'trx' && <TrxTransformsDialog server={modal.server} onClose={() => setModal(null)} />}
      {result && <ServerResultDialog result={result} onClose={() => setResult(null)} />}
      <Dialog open={modal?.kind === 'delete'} title={t('remote.delete.title')} onClose={() => setModal(null)}>
        <p className="mb-s4 text-14">{t('remote.delete.confirm', { name: modal?.kind === 'delete' ? modal.server.name : '' })}</p>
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
  busy: boolean
  onToggle: (on: boolean) => void
  onRun: (kind: 'manifest' | 'test') => void
  onModal: (kind: 'edit' | 'trx' | 'delete') => void
}

function ServerRow({ s, fmt, busy, onToggle, onRun, onModal }: RowProps) {
  const { t } = useTranslation()
  const problems = (s.manifest_error ?? '').split('\n').filter((l) => l.trim())
  const btn = (key: string, onClick: () => void, variant: 'secondary' | 'ghost' = 'secondary') => (
    <Button key={key} variant={variant} disabled={busy} onClick={onClick}>
      {t(`remote.action.${key}`)}
      {' '}
      <span className="sr-only">{s.name}</span>
    </Button>
  )
  return (
    <tr>
      <td className={td}>
        <div className="font-mono font-medium">{s.name}</div>
        <div className="mt-s1 flex flex-wrap gap-s1">
          <Badge>{t(`remote.kind.${s.kind}`)}</Badge>
          {s.package && <Badge>{t('remote.from_package', { id: s.package })}</Badge>}
        </div>
      </td>
      <td className={`${td} break-all font-mono text-13`}>{s.url}</td>
      <td className={td}>
        <Switch label={t('remote.switch', { name: s.name })} hideLabel showState checked={s.enabled} busy={busy} onChange={onToggle} />
      </td>
      <td className={td}>
        <span className="inline-flex items-center gap-s1 text-13">
          <KeyRound size={16} strokeWidth={1.75} aria-hidden />
          {s.has_token ? t('remote.token_yes') : t('remote.token_no')}
        </span>
      </td>
      <td className={td}>{s.transforms.length}</td>
      <td className={td}>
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
          {btn('delete', () => onModal('delete'), 'ghost')}
        </div>
      </td>
    </tr>
  )
}
