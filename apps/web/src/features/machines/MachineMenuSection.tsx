import './texts'
import { useQuery } from '@tanstack/react-query'
import { Workflow } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useGraphStore } from '@/features/graph/store'
import { useRuns } from '@/features/transforms/runs'
import { listMachines } from './api'
import type { MachineSummary } from './api'
import { MachineChips, requirementsOf, useTransformIndex } from './MachineChips'
import { machineName, MACHINES_KEY } from './MachinesPage'
import { useMachineRuns } from './useMachineRuns'

/** Tipo y sus antepasados (una machine de `rastro.Hash` acepta un `rastro.SHA256Hash`). */
function lineage(typeId: string | undefined): string[] {
  if (!typeId) return []
  const ty = useGraphStore.getState().types[typeId]
  return [typeId, ...(ty?.ancestors ?? [])]
}

/** Entidades de `ids` que la machine acepta como entrada (por tipo, con herencia). */
export function machineTargets(m: Pick<MachineSummary, 'inputs'>, ids: string[], typeOf: (id: string) => string | undefined): string[] {
  return ids.filter((id) => lineage(typeOf(id)).some((ty) => m.inputs.includes(ty)))
}

/**
 * Sección «Machines» del menú contextual de entidades (DESIGN_SYSTEM §17.2): las machines cuya entrada acepta la
 * selección, encima de los sets de transforms. Elegir una abre el diálogo de lanzar. Sus elementos son `menuitem`
 * y entran en las flechas del menú; el menú no se abre en modo lectura.
 */
export function MachineMenuSection({ ids, query }: { ids: string[]; query: string }) {
  const { t, i18n } = useTranslation()
  const list = useQuery({ queryKey: MACHINES_KEY, queryFn: listMachines, staleTime: 30_000 })
  const { byId } = useTransformIndex()
  const model = useGraphStore.getState().engine?.model
  const typeOf = (id: string) => model?.entities.get(id)?.type_id
  const q = query.trim().toLowerCase()
  // solo machines con forma (un error del servidor no pinta filas raras)
  const rows = (Array.isArray(list.data) ? list.data : [])
    .filter((m) => typeof m?.ref === 'string' && Array.isArray(m.inputs))
    .map((m) => ({ m, targets: machineTargets(m, ids, typeOf), name: machineName(m, i18n.language) }))
    .filter((r) => r.targets.length > 0 && (!q || r.name.toLowerCase().includes(q) || r.m.ref.toLowerCase().includes(q)))
  if (!rows.length) return null

  const open = (m: MachineSummary, targets: string[]) => {
    if (!m.available) return
    useRuns.getState().closeMenu()
    useMachineRuns.getState().openLaunch(m.ref, targets)
  }

  return (
    <div role="group" aria-label={t('machines.menu.title')} className="border-b border-line py-s1">
      <div className="flex items-center gap-s1 px-s3 py-s1 text-12 text-ink-2">
        <Workflow size={16} strokeWidth={1.75} aria-hidden />
        <span>{t('machines.menu.title')}</span>
      </div>
      {rows.map(({ m, targets, name }) => (
        <button
          key={m.ref}
          type="button"
          role="menuitem"
          tabIndex={-1}
          aria-disabled={!m.available || undefined}
          onClick={() => open(m, targets)}
          className="group flex min-h-[44px] w-full items-center gap-s2 px-s3 py-s1 text-left hover:bg-panel-2 focus-visible:bg-panel-2 focus-visible:outline-offset-[-2px] pointer-fine:min-h-8"
        >
          <span className="min-w-0 flex-1">
            <span className="block truncate group-aria-disabled:opacity-50">{name}</span>
            <span className="block truncate text-12 text-ink-2">
              {t('machines.steps_count', { count: m.steps })}
              {targets.length < ids.length && ` · ${t('machines.menu.applies', { count: targets.length, total: ids.length })}`}
              {!m.available && ` · ${t('machines.menu.unavailable')}`}
            </span>
          </span>
          <span className="inline-flex group-aria-disabled:opacity-50">
            <MachineChips req={{ ...requirementsOf(m.transforms ?? [], byId), trigger: m.triggers > 0 }} />
          </span>
        </button>
      ))}
    </div>
  )
}
