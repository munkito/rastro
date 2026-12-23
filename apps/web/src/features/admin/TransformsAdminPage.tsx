import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Footprints, Lock, Mail, ShieldAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Page, Panel, TableWrap, td, th } from '@/ui/Page'
import { errorText } from '@/lib/errors'
import { RemoteChip } from '@/features/transforms/RemoteChip'
import { ApiKeysPanel } from './ApiKeysPanel'
import { KeyAssistantPanel } from './KeyAssistantPanel'
import { PackageTermsDialog } from './PackageTermsDialog'
import { Switch } from './Switch'
import { TransformSettingsForm } from './TransformSettingsForm'
import { listAdminTransforms, needsTerms, patchTransform, setPackage } from './transformsApi'
import type { AdminPackage, AdminTransform } from './transformsApi'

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
  // F6b-2 (D2): un paquete apagado por defecto con condiciones se activa desde su diálogo
  const [termsFor, setTermsFor] = useState<AdminPackage | null>(null)
  const acceptPkg = useMutation({
    mutationFn: (id: string) => setPackage(id, true, true),
    onSuccess: () => setTermsFor(null),
    onSettled: refresh,
  })
  const onPackage = (p: AdminPackage, on: boolean) => {
    if (needsTerms(p, on)) {
      acceptPkg.reset()
      setTermsFor(p)
    } else togglePkg.mutate({ id: p.id, on })
  }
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
  const busyPkg = togglePkg.isPending ? togglePkg.variables?.id : acceptPkg.isPending ? acceptPkg.variables : undefined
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
                // nombre a la izquierda (puede partirse) e interruptor siempre a la derecha, alineado en todas las filas;
                // la etiqueta del interruptor repetía el nombre y empujaba el interruptor debajo en los largos
                <li key={p.id} className="flex items-center justify-between gap-s3 border-b border-line py-s1 last:border-b-0">
                  <span className="min-w-0 break-words">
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
                    onChange={(on) => onPackage(p, on)}
                    hideLabel
                    showState
                  />
                </li>
              ))}
            </ul>
          </Panel>
          {data.data.packages.map((p) => {
            const items = data.data.transforms.filter((x) => x.package === p.id && !x.remote)
            if (items.length === 0) return null
            return (
              <Panel key={p.id} title={t('admin.transforms.package_group', { name: p.name })}>
                {!p.enabled && <p className="mb-s2 text-13 text-ink-2">{t('admin.transforms.package_off')}</p>}
                <SetTables
                  label={p.name}
                  items={items}
                  editing={editing}
                  setEditing={setEditing}
                  onToggle={(id, on) => toggleTr.mutate({ id, on })}
                  busyTr={busyTr}
                />
              </Panel>
            )
          })}
          {[...groupRemote(data.data.transforms)].map(([server, items]) => (
            <Panel key={server} title={t('admin.transforms.remote_group', { name: server })}>
              <SetTables
                label={server}
                items={items}
                editing={editing}
                setEditing={setEditing}
                onToggle={(id, on) => toggleTr.mutate({ id, on })}
                busyTr={busyTr}
              />
            </Panel>
          ))}
        </>
      )}
      <KeyAssistantPanel />
      <ApiKeysPanel scope="org" />
      <PackageTermsDialog
        pkg={termsFor}
        busy={acceptPkg.isPending}
        error={acceptPkg.error}
        onAccept={() => termsFor && acceptPkg.mutate(termsFor.id)}
        onClose={() => setTermsFor(null)}
      />
    </Page>
  )
}

/** Los transforms de servidores remotos, por servidor (su set es `remote.<servidor>`). */
function groupRemote(items: AdminTransform[]): Map<string, AdminTransform[]> {
  const map = new Map<string, AdminTransform[]>()
  for (const tr of items) if (tr.remote) map.set(tr.server ?? tr.package, [...(map.get(tr.server ?? tr.package) ?? []), tr])
  return new Map([...map.entries()].sort(([a], [b]) => a.localeCompare(b)))
}

interface SetTablesProps {
  label: string
  items: AdminTransform[]
  editing: string | null
  setEditing: (id: string | null) => void
  onToggle: (id: string, on: boolean) => void
  busyTr: string | undefined
}

/** Una tabla por set con los transforms de un paquete o de un servidor remoto. */
function SetTables({ label, items, editing, setEditing, onToggle, busyTr }: SetTablesProps) {
  const { t } = useTranslation()
  return (
    <>
      {groupBySet(items).map(([set, trs]) => (
        <div key={set} className="mb-s3">
          <h3 className="mb-s1 text-13 font-semibold text-ink-2">{t('admin.transforms.set', { name: set })}</h3>
          <TableWrap label={`${label} / ${set}`}>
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
                  onToggle={(on) => onToggle(tr.id, on)}
                  onEdit={() => setEditing(editing === tr.id ? null : tr.id)}
                  onDone={() => setEditing(null)}
                  busy={busyTr === tr.id}
                />
              ))}
            </tbody>
          </TableWrap>
        </div>
      ))}
    </>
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
            {tr.remote && <RemoteChip server={tr.server} />}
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
            {tr.contact_email_required && tr.contact_email_missing && (
              <span className={chip}>
                <Mail size={16} strokeWidth={1.75} className="text-warn" aria-hidden />
                <span aria-hidden>{t('admin.transforms.chip_contact')}</span>
                <span className="sr-only">{t('transforms.contact_email_missing')}</span>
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
