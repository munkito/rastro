import './texts'
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { OutputPanel } from '@/features/transforms/OutputPanel'
import { useRuns } from '@/features/transforms/runs'
import { Tabs } from '@/ui/Tabs'
import { MachineRunPanel } from './MachineRunPanel'
import { useMachineRuns } from './useMachineRuns'
import type { BottomTab } from './useMachineRuns'

/** ¿Se ve el panel inferior? «Salida» o una ejecución de machine abierta. */
export const useBottomOpen = () => {
  const output = useRuns((s) => s.panelOpen)
  const machine = useMachineRuns((s) => s.panelOpen && s.view !== null)
  return output || machine
}

/** Cierra el panel inferior entero (las dos pestañas). */
export function closeBottom(): void {
  useRuns.getState().setPanel(false)
  useMachineRuns.getState().setPanel(false)
}

/**
 * Panel inferior del grafo (DESIGN_SYSTEM §17.2): «Salida» de transforms y, si hay una ejecución de machine, la
 * pestaña «Machine» con su panel. Sin ejecución de machine es el panel de salida de siempre.
 */
export function BottomPanel() {
  const { t } = useTranslation()
  const hasRun = useMachineRuns((s) => s.view !== null)
  const tab = useMachineRuns((s) => s.tab)
  const runs = useRuns((s) => s.runs.length)
  // un transform nuevo se ve en «Salida»
  const seen = useRef(runs)
  useEffect(() => {
    if (runs > seen.current) useMachineRuns.getState().setTab('output')
    seen.current = runs
  }, [runs])
  if (!hasRun) return <OutputPanel onClose={closeBottom} />
  const pick = (id: BottomTab) => {
    useMachineRuns.getState().setTab(id)
    if (id === 'output') useRuns.getState().setPanel(true)
  }
  return (
    <div className="flex h-full min-h-0 flex-col [&>div]:flex [&>div]:min-h-0 [&>div]:flex-1 [&>div]:flex-col [&_[role=tablist]]:mb-0 [&_[role=tabpanel]]:min-h-0 [&_[role=tabpanel]]:flex-1">
      <Tabs
        label={t('machines.panel.tabs')}
        tabs={[
          { id: 'output', label: t('machines.panel.tab_output') },
          { id: 'machine', label: t('machines.panel.tab_machine') },
        ]}
        value={tab}
        onChange={pick}
      >
        {tab === 'machine' ? <MachineRunPanel onClose={closeBottom} /> : <OutputPanel onClose={closeBottom} />}
      </Tabs>
    </div>
  )
}
