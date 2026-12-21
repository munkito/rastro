import './texts'
import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, Plus, TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { canCreateCase, useMe } from '@/features/auth/useAuth'
import { typeName, useCatalog } from '@/features/graph/catalog'
import { machineErrorText } from './errors'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { SelectInput, TextInput } from '@/ui/Field'
import { Page, TableWrap, td, th } from '@/ui/Page'
import { deleteMachine, duplicateMachine, listMachines } from './api'
import type { MachineSummary } from './api'
import { MachineChips, requirementsOf, useTransformIndex } from './MachineChips'

export const MACHINES_KEY = ['machines']
const linkBtn =
  'inline-flex min-h-[44px] items-center rounded-md px-s2 text-14 font-medium text-ink underline hover:bg-panel-2 pointer-fine:h-8 pointer-fine:min-h-0'
const newLink =
  'inline-flex min-h-[44px] items-center gap-s2 rounded-md bg-accent px-s3 text-14 font-medium text-accent-ink hover:brightness-110 pointer-fine:h-8 pointer-fine:min-h-0'

type Origin = 'all' | 'package' | 'custom'

/** Nombre en el idioma de la interfaz. */
export const machineName = (m: Pick<MachineSummary, 'display_name' | 'display_name_en'>, lang: string) =>
  lang === 'en' && m.display_name_en ? m.display_name_en : m.display_name

/** Página «Machines» (F5-23, DESIGN_SYSTEM §17.2): lista, filtros, duplicar y borrar. */
export function MachinesPage() {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const nav = useNavigate()
  const canWrite = canCreateCase(useMe().data?.role)
  const list = useQuery({ queryKey: MACHINES_KEY, queryFn: listMachines })
  const cat = useCatalog()
  const { byId, nameOf } = useTransformIndex()
  const [query, setQuery] = useState('')
  const [origin, setOrigin] = useState<Origin>('all')
  const [doomed, setDoomed] = useState<MachineSummary | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const status = useRef<HTMLDivElement>(null)
  const refresh = () => void qc.invalidateQueries({ queryKey: MACHINES_KEY })

  const dup = useMutation({
    mutationFn: (m: MachineSummary) => duplicateMachine(m.ref),
    onSuccess: (copy) => {
      refresh()
      setDone(t('machines.duplicated', { name: machineName(copy, i18n.language) }))
      nav(`/machines/${encodeURIComponent(copy.ref)}`)
    },
  })
  const del = useMutation({
    mutationFn: (m: MachineSummary) => deleteMachine(m.ref),
    onSuccess: (_v, m) => {
      refresh()
      setDoomed(null)
      setDone(t('machines.deleted', { name: machineName(m, i18n.language) }))
      requestAnimationFrame(() => status.current?.focus())
    },
  })

  const lang = i18n.language
  const q = query.trim().toLowerCase()
  const rows = (list.data ?? []).filter(
    (m) => (origin === 'all' || m.source === origin) && (!q || [m.display_name, m.display_name_en ?? '', m.description].some((s) => s.toLowerCase().includes(q))),
  )
  const types = new Map((cat.data?.types ?? []).map((ty) => [ty.id as string, ty]))
  const inputName = (id: string) => (types.get(id) ? typeName(types.get(id)!, lang) : id)
  const error = dup.error

  return (
    <Page
      title={t('machines.title')}
      actions={
        canWrite && (
          <Link to="/machines/new" className={newLink}>
            <Plus size={16} strokeWidth={1.75} aria-hidden />
            {t('machines.new')}
          </Link>
        )
      }
    >
      <p className="mb-s4 max-w-prose text-14 text-ink-2">{t('machines.intro')}</p>
      <div ref={status} tabIndex={-1} className="outline-none">
        {done && <Alert kind="ok" className="mb-s4">{done}</Alert>}
      </div>
      {error ? <Alert className="mb-s4">{machineErrorText(t, error)}</Alert> : null}
      <div role="search" aria-label={t('machines.filter.label')} className="mb-s3 flex flex-wrap items-end gap-s3">
        <div className="min-w-0 flex-1 sm:max-w-xs">
          <TextInput label={t('machines.filter.search')} type="search" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <SelectInput label={t('machines.filter.origin')} value={origin} onChange={(e) => setOrigin(e.target.value as Origin)}>
          <option value="all">{t('machines.filter.all')}</option>
          <option value="package">{t('machines.filter.package')}</option>
          <option value="custom">{t('machines.filter.custom')}</option>
        </SelectInput>
      </div>
      {list.isError && (
        <Alert className="mb-s4">
          <span className="mr-s2">{machineErrorText(t, list.error)}</span>
          <Button variant="secondary" loading={list.isFetching} onClick={() => void list.refetch()}>
            {t('machines.retry')}
          </Button>
        </Alert>
      )}
      {list.isLoading && (
        <p role="status" className="text-14 text-ink-2">
          {t('machines.loading')}
        </p>
      )}
      {list.data && rows.length === 0 && list.data.length > 0 && <p className="text-14 text-ink-2">{t('machines.no_match')}</p>}
      {list.data && list.data.length === 0 && (
        <div className="flex max-w-prose flex-col items-start gap-s3 rounded-md border border-line p-s4">
          <p className="text-14">{t('machines.empty')}</p>
          {canWrite && (
            <>
              <p className="text-13 text-ink-2">{t('machines.empty_cta')}</p>
              <Link to="/machines/new" className={newLink}>
                <Plus size={16} strokeWidth={1.75} aria-hidden />
                {t('machines.new')}
              </Link>
            </>
          )}
        </div>
      )}
      {rows.length > 0 && (
        <TableWrap label={t('machines.title')} cards>
          <thead>
            <tr>
              <th className={th}>{t('machines.col.name')}</th>
              <th className={th}>{t('machines.col.origin')}</th>
              <th className={th}>{t('machines.col.input')}</th>
              <th className={th}>{t('machines.col.steps')}</th>
              <th className={th}>{t('machines.col.flags')}</th>
              <th className={th}>{t('machines.col.available')}</th>
              <th className={th}>
                <span className="sr-only">{t('machines.col.actions')}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((m) => {
              const name = machineName(m, lang)
              const req = { ...requirementsOf(m.transforms ?? [], byId), trigger: m.triggers > 0, schedule: Boolean(m.schedule) }
              return (
                <tr key={m.ref}>
                  <td className={td} data-label={t('machines.col.name')}>
                    <div className="font-medium">{name}</div>
                    {m.source === 'package' && <div className="break-all font-mono text-12 text-ink-2">{m.ref}</div>}
                    {m.description && <div className="text-13 text-ink-2">{m.description}</div>}
                  </td>
                  <td className={td} data-label={t('machines.col.origin')}>
                    <span className="inline-flex rounded-sm border border-line px-s1 text-12 text-ink-2">
                      {m.source === 'package' ? t('machines.origin_package', { name: m.package }) : t('machines.origin_custom')}
                    </span>
                  </td>
                  <td className={td} data-label={t('machines.col.input')}>
                    <ul className="flex flex-col gap-px">
                      {m.inputs.map((i) => (
                        <li key={i} className="inline-flex items-center gap-s1">
                          {types.get(i) && <img src={`/api/catalog/icons/${encodeURIComponent(types.get(i)!.icon)}.svg`} alt="" width={16} height={16} className="shrink-0 dark:invert" />}
                          {inputName(i)}
                        </li>
                      ))}
                    </ul>
                  </td>
                  <td className={`${td} tabular-nums`} data-label={t('machines.col.steps')}>
                    {m.steps}
                  </td>
                  <td className={td} data-label={t('machines.col.flags')}>
                    <MachineChips req={req} />
                  </td>
                  <td className={td} data-label={t('machines.col.available')}>
                    {m.available ? (
                      <span className="inline-flex items-center gap-s1 text-ok">
                        <CheckCircle2 size={16} strokeWidth={1.75} aria-hidden />
                        {t('machines.available')}
                      </span>
                    ) : (
                      <span className="inline-flex items-start gap-s1 text-err">
                        <TriangleAlert size={16} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0" />
                        {m.unavailable.length
                          ? t('machines.unavailable', { names: m.unavailable.map((u) => nameOf(u.transform)).join(', ') })
                          : t('machines.unavailable_short')}
                      </span>
                    )}
                  </td>
                  <td className={td} data-label={t('machines.col.actions')}>
                    <div className="flex flex-wrap gap-s1">
                      <Link to={`/machines/${encodeURIComponent(m.ref)}`} className={linkBtn} aria-label={t(m.editable ? 'machines.edit_named' : 'machines.view_named', { name })}>
                        {t(m.editable ? 'machines.edit' : 'machines.view')}
                      </Link>
                      {canWrite && (
                        <Button variant="ghost" loading={dup.isPending && dup.variables?.ref === m.ref} aria-label={t('machines.duplicate_named', { name })} onClick={() => dup.mutate(m)}>
                          {t('machines.duplicate')}
                        </Button>
                      )}
                      {m.editable && (
                        <Button variant="ghost" className="text-err" aria-label={t('machines.delete_named', { name })} onClick={() => setDoomed(m)}>
                          {t('machines.delete')}
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </TableWrap>
      )}
      <Dialog open={doomed !== null} title={t('machines.delete_title')} onClose={() => (del.reset(), setDoomed(null))}>
        {doomed && (
          <>
            <p className="mb-s4 text-14">{t('machines.delete_body', { name: machineName(doomed, lang) })}</p>
            {del.error ? <Alert className="mb-s4">{machineErrorText(t, del.error)}</Alert> : null}
            <div className="flex flex-wrap justify-end gap-s2">
              <Button onClick={() => (del.reset(), setDoomed(null))}>{t('common.cancel')}</Button>
              <Button variant="danger" loading={del.isPending} onClick={() => del.mutate(doomed)}>
                {t('machines.delete_confirm', { name: machineName(doomed, lang) })}
              </Button>
            </div>
          </>
        )}
      </Dialog>
    </Page>
  )
}
