import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Footprints, Lock, ShieldAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Page, Panel, TableWrap, td, th } from '@/ui/Page'
import { errorText } from '@/lib/errors'
import { ApiKeysPanel } from './ApiKeysPanel'
import { Switch } from './Switch'
import { TransformSettingsForm } from './TransformSettingsForm'
import { listAdminTransforms, patchTransform, setPackage } from './transformsApi'
import type { AdminTransform } from './transformsApi'

const QK = ['admin-transforms']
const chip = 'inline-flex items-center gap-s1 rounded-sm border border-line px-s2 text-13'

function groupBySet(items: AdminTransform[]): [string, AdminTransform[]][] {
  const map = new Map<string, AdminTransform[]>()
  for (const tr of items) map.set(tr.set, [...(map.get(tr.set) ?? []), tr])
  return [...map.entries()].sort(([a], [b]) => a.localeCompare(b))
}

export function TransformsAdminPage() {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const data = useQuery({ queryKey: QK, queryFn: listAdminTransforms })
  const [editing, setEditing] = useState<string | null>(null)
  const refresh = () => void qc.invalidateQueries({ queryKey: QK })
  const togglePkg = useMutation({
    mutationFn: (v: { id: string; on: boolean }) => setPackage(v.id, v.on),
    onSettled: refresh,
  })
  const toggleTr = useMutation({
    mutationFn: (v: { id: string; on: boolean }) => patchTransform(v.id, { enabled: v.on }),
    onSettled: refresh,
  })
  const error = data.error ?? togglePkg.error ?? toggleTr.error
  const errRef = useRef<HTMLDivElement>(null)
  const toggleError = togglePkg.error ?? toggleTr.error
  useEffect(() => {
    if (toggleError) errRef.current?.focus()
  }, [toggleError])
  const busyPkg = togglePkg.isPending ? togglePkg.variables?.id : undefined
  const busyTr = toggleTr.isPending ? toggleTr.variables?.id : undefined

  return (
    <Page title={t('admin.transforms.title')}>
      {error ? (
        <div ref={errRef} tabIndex={-1} className="mb-s4 outline-none">
          <Alert>{errorText(t, error)}</Alert>
        </div>
      ) : null}
      {data.isLoading && (
        <p role="status" aria-busy="true" className="mb-s4 text-14 text-ink-2">
          {t('common.loading')}
        </p>
      )}
      {data.data && data.data.packages.length === 0 && <p className="mb-s4 text-14 text-ink-2">{t('admin.transforms.empty')}</p>}
      {data.data && (
        <>
          <Panel title={t('admin.transforms.packages')}>
            <ul className="flex flex-col gap-s1">
              {data.data.packages.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center justify-between gap-s2">
                  <span>
                    <span className="font-medium">{p.name}</span>{' '}
                    <span className="font-mono text-13 text-ink-2">
                      {p.id} {p.version}
                    </span>
                  </span>
                  <Switch
                    label={t('admin.transforms.package_switch', {
                      name: p.name,
                    })}
                    checked={p.enabled}
                    busy={busyPkg === p.id}
                    onChange={(on) => togglePkg.mutate({ id: p.id, on })}
                  />
                </li>
              ))}
            </ul>
          </Panel>
          {data.data.packages.map((p) => {
            const items = data.data.transforms.filter((x) => x.package === p.id)
            if (items.length === 0) return null
            return (
              <Panel key={p.id} title={t('admin.transforms.package_group', { name: p.name })}>
                {!p.enabled && <p className="mb-s2 text-13 text-ink-2">{t('admin.transforms.package_off')}</p>}
                {groupBySet(items).map(([set, trs]) => (
                  <div key={set} className="mb-s3">
                    <h3 className="mb-s1 text-13 font-semibold text-ink-2">{t('admin.transforms.set', { name: set })}</h3>
                    <TableWrap label={`${p.name} / ${set}`}>
                      <thead>
                        <tr>
                          <th className={th}>{t('admin.transforms.transform')}</th>
                          <th className={th}>{t('admin.transforms.source')}</th>
                          <th className={th}>{t('admin.transforms.flags')}</th>
                          <th className={th}>{t('admin.transforms.enabled')}</th>
                          <th className={th}>
                            <span className="sr-only">{t('admin.transforms.actions')}</span>
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {trs.map((tr) => (
                          <TransformRow
                            key={tr.id}
                            tr={tr}
                            open={editing === tr.id}
                            onToggle={(on) => toggleTr.mutate({ id: tr.id, on })}
                            onEdit={() => setEditing(editing === tr.id ? null : tr.id)}
                            onDone={() => setEditing(null)}
                            busy={busyTr === tr.id}
                          />
                        ))}
                      </tbody>
                    </TableWrap>
                  </div>
                ))}
              </Panel>
            )
          })}
        </>
      )}
      <ApiKeysPanel scope="org" />
    </Page>
  )
}

function TransformRow(p: { tr: AdminTransform; open: boolean; busy: boolean; onToggle: (on: boolean) => void; onEdit: () => void; onDone: () => void }) {
  const { t } = useTranslation()
  const { tr } = p
  return (
    <>
      <tr>
        <td className={td}>
          <div className="font-medium">{tr.display_name}</div>
          <div className="font-mono text-12 text-ink-2">{tr.id}</div>
        </td>
        <td className={`${td} font-mono`}>{tr.source}</td>
        <td className={td}>
          <span className="inline-flex flex-wrap items-center gap-s2">
            {tr.requires_api_key && (
              <span className={chip}>
                <Lock size={16} strokeWidth={1.75} aria-hidden />
                <span aria-hidden>{t('admin.transforms.chip_key')}</span>
                <span className="sr-only">
                  {t('admin.transforms.needs_key', {
                    source: tr.requires_api_key,
                  })}
                </span>
              </span>
            )}
            {tr.active && (
              <span className={chip}>
                <Footprints size={16} strokeWidth={1.75} className="text-warn" aria-hidden />
                <span aria-hidden>{t('admin.transforms.chip_active')}</span>
                <span className="sr-only">{t('admin.transforms.active_flag')}</span>
              </span>
            )}
            {tr.personal_data && (
              <span className={chip}>
                <ShieldAlert size={16} strokeWidth={1.75} className="text-warn" aria-hidden />
                <span aria-hidden>{t('admin.transforms.chip_personal')}</span>
                <span className="sr-only">{t('admin.transforms.personal_data')}</span>
              </span>
            )}
          </span>
        </td>
        <td className={td}>
          <Switch
            label={t('admin.transforms.transform_switch', {
              name: tr.display_name,
            })}
            hideLabel
            showState
            checked={tr.own_enabled}
            busy={p.busy}
            onChange={p.onToggle}
          />
        </td>
        <td className={td}>
          <Button variant="secondary" aria-expanded={p.open} onClick={p.onEdit}>
            {t('admin.transforms.settings')}
            <span className="sr-only"> {tr.display_name}</span>
          </Button>
        </td>
      </tr>
      {p.open && (
        <tr>
          <td colSpan={5} className={td}>
            <TransformSettingsForm tr={tr} onDone={p.onDone} />
          </td>
        </tr>
      )}
    </>
  )
}
