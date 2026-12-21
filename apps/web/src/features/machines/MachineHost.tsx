import './texts'
import { useEffect, useRef } from 'react'
import { useTheme } from '@/app/theme'
import { LaunchMachineDialog } from './LaunchMachineDialog'
import { MachinePromptDialog } from './MachinePromptDialog'
import { applyHalos, createStepColors, prefersReducedMotion } from './stepColors'
import { useMachineRuns } from './useMachineRuns'

/** Colores por paso: los pinta mientras el panel está abierto y hasta 60 s después del final (F5-24). */
export function useStepColors(): void {
  const view = useMachineRuns((s) => s.view)
  const open = useMachineRuns((s) => s.panelOpen)
  const finishedAt = useMachineRuns((s) => s.finishedAt)
  const theme = useTheme((s) => s.theme)
  const ctl = useRef<ReturnType<typeof createStepColors> | null>(null)
  useEffect(() => {
    const c = createStepColors({ apply: applyHalos, reducedMotion: prefersReducedMotion, now: () => Date.now() })
    ctl.current = c
    return () => {
      c.dispose()
      ctl.current = null
    }
  }, [])
  useEffect(() => {
    ctl.current?.update({ open: open && view !== null, finishedAt, produced: view?.produced ?? {}, theme })
  }, [open, view, finishedAt, theme])
}

/**
 * Lo de machines que vive en la página del grafo: ata la ejecución al grafo y al usuario, pinta los colores por
 * paso y monta los diálogos de lanzar y de pregunta. El panel va en `BottomPanel`.
 */
export function MachineHost({ graphId, me }: { graphId: string; me: string | null }) {
  useEffect(() => {
    useMachineRuns.getState().bind(graphId, me)
  }, [graphId, me])
  useEffect(() => () => useMachineRuns.getState().bind(null), [])
  useStepColors()
  return (
    <>
      <LaunchMachineDialog />
      <MachinePromptDialog />
    </>
  )
}
