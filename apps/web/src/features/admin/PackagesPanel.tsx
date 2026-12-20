import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Badge } from '@/ui/Badge'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Panel, TableWrap, td, th } from '@/ui/Page'
import { ApiError } from '@/lib/api'
import { InstallPackageDialog } from './InstallPackageDialog'
import { listPackages, PACKAGES_KEY, uninstallPackage } from './packagesApi'
import type { PackageInfo } from './packagesApi'
import { SERVERS_KEY } from './remoteApi'
import { errorInfo, remoteErrorText } from './remoteErrors'

/** Pestaña «Paquetes»: incluidos e instalados, con su firma, huella y estado. */
const PKG_COLS = ['id', 'version', 'source', 'signer', 'sha', 'types', 'servers'] as const

export function PackagesPanel() {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const list = useQuery({ queryKey: PACKAGES_KEY, queryFn: listPackages })
  const [installing, setInstalling] = useState(false)
  const [done, setDone] = useState<string | null>(null)
  const [toRemove, setToRemove] = useState<PackageInfo | null>(null)
  const titleRef = useRef<HTMLHeadingElement>(null)
  const [focusTitle, setFocusTitle] = useState(false)
  useEffect(() => {
    if (focusTitle) {
      titleRef.current?.focus()
      setFocusTitle(false)
    }
  }, [focusTitle])
  const remove = useMutation({
    mutationFn: (id: string) => uninstallPackage(id),
    onSuccess: (_r, id) => {
      setToRemove(null)
      setDone(t('packages.uninstalled', { id }))
      void qc.invalidateQueries({ queryKey: PACKAGES_KEY })
      void qc.invalidateQueries({ queryKey: SERVERS_KEY })
      setFocusTitle(true)
    },
  })
  const packages = list.data && Array.isArray(list.data.packages) ? list.data.packages : null
  const inUse = remove.error instanceof ApiError && remove.error.code === 'package_in_use' ? errorInfo(remove.error).data.entities : null

  return (
    <div>
      <Panel
        title={t('packages.title')}
        titleRef={titleRef}
        actions={
          <Button variant="primary" onClick={() => { setDone(null); setInstalling(true) }}>
            <Plus size={16} strokeWidth={1.75} aria-hidden />
            {t('packages.install_button')}
          </Button>
        }
      >
        <p className="mb-s3 text-13 text-ink-2">{t('packages.intro')}</p>
        {done && (
          <Alert kind="ok" className="mb-s3">
            {done}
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
        {list.isLoading && (
          <p role="status" aria-busy="true" className="text-14 text-ink-2">
            {t('common.loading')}
          </p>
        )}
        {list.data && list.data.trusted_keys === 0 && <p className="mb-s3 text-13 text-ink-2">{t('packages.no_trusted_keys')}</p>}
        {packages && (
          <TableWrap label={t('packages.title')} cards>
            <thead>
              <tr>
                {PKG_COLS.map((c) => (
                  <th key={c} className={th}>
                    {t(`packages.col.${c}`)}
                  </th>
                ))}
                <th className={th}>
                  <span className="sr-only">{t('packages.col.actions')}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {packages.map((p) => (
                <PackageRow key={p.id} p={p} onRemove={() => { remove.reset(); setToRemove(p) }} />
              ))}
            </tbody>
          </TableWrap>
        )}
      </Panel>
      {installing && <InstallPackageDialog trustedKeys={list.data?.trusted_keys ?? 0} onClose={() => setInstalling(false)} onInstalled={(name) => setDone(t('packages.installed', { name }))} />}
      <Dialog open={toRemove !== null} title={t('packages.uninstall.title')} onClose={() => setToRemove(null)}>
        <p className="mb-s3 text-14">{t('packages.uninstall.confirm', { id: toRemove?.id ?? '', version: toRemove?.version ?? '' })}</p>
        {toRemove && toRemove.servers.length > 0 && <p className="mb-s3 text-13 text-ink-2">{t('packages.uninstall.servers', { count: toRemove.servers.length })}</p>}
        {remove.error ? (
          <Alert className="mb-s3">
            {inUse !== null ? t('packages.uninstall.in_use', { count: Number(inUse) || 0 }) : remoteErrorText(t, remove.error)}
          </Alert>
        ) : null}
        <div className="flex justify-end gap-s2">
          <Button variant="ghost" onClick={() => setToRemove(null)}>
            {t('remote.cancel')}
          </Button>
          <Button variant="danger" loading={remove.isPending} onClick={() => toRemove && remove.mutate(toRemove.id)}>
            {t('packages.uninstall.action')}
          </Button>
        </div>
      </Dialog>
    </div>
  )
}

function PackageRow({ p, onRemove }: { p: PackageInfo; onRemove: () => void }) {
  const { t } = useTranslation()
  const builtin = p.source === 'builtin'
  const broken = p.broken ? (Array.isArray(p.broken) ? p.broken : [p.broken]) : []
  return (
    <tr>
      <td className={td} data-label={t('packages.col.id')}>
        <div className="font-medium">{p.name}</div>
        <div className="font-mono text-13 text-ink-2">{p.id}</div>
        {broken.length > 0 && (
          <div className="mt-s1 text-13 text-err">
            <p className="flex items-center gap-s1 font-medium">
              <TriangleAlert size={16} strokeWidth={1.75} aria-hidden />
              {t('packages.broken')}
            </p>
            <ul className="list-disc pl-s4">
              {broken.map((b, i) => (
                <li key={i}>{b}</li>
              ))}
            </ul>
          </div>
        )}
      </td>
      <td className={`${td} font-mono`} data-label={t('packages.col.version')}>{p.version ?? '—'}</td>
      <td className={td} data-label={t('packages.col.source')}>
        <Badge>{t(`packages.source.${p.source}`)}</Badge>
        {p.url && <div className="mt-s1 break-all font-mono text-13 text-ink-2">{p.url}</div>}
      </td>
      <td className={`${td} text-13`} data-label={t('packages.col.signer')}>
        {builtin ? <span className="text-ink-2">{t('packages.signer_builtin')}</span> : p.signed ? <span className="break-all font-mono">{p.signer}</span> : t('packages.unsigned')}
      </td>
      <td className={`${td} font-mono text-13`} data-label={t('packages.col.sha')} title={p.sha256 ?? undefined}>
        {p.sha256 ? p.sha256.slice(0, 12) : '—'}
        {p.sha256 && <span className="sr-only"> {t('packages.sha_full', { sha: p.sha256 })}</span>}
      </td>
      <td className={td} data-label={t('packages.col.types')}>{p.types}</td>
      <td className={`${td} text-13`} data-label={t('packages.col.servers')}>{p.servers.length === 0 ? '—' : p.servers.map((s) => s.name).join(', ')}</td>
      <td className={td}>
        {!builtin && (
          <Button variant="secondary" className="text-err" onClick={onRemove}>
            {t('packages.uninstall.button')}
            {' '}
            <span className="sr-only">{p.id}</span>
          </Button>
        )}
      </td>
    </tr>
  )
}
