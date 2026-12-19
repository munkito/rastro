import { useEffect } from 'react'
import { useTheme } from '@/app/theme'
import { useViewStore } from '../analysis/viewStore'
import { useGraphStore } from '../graph/store'
import { forgetPrefs, loadPrefs } from './prefs'
import { recompute, resetViewlets, setViewlet, useViewletStore } from './store'

const RECOMPUTE_DELAY_MS = 800

/** Carga las vistas guardadas del grafo y mantiene el viewlet al día cuando cambian el grafo o lo oculto. */
export function useViewlets(graphId: string): void {
  const phase = useGraphStore((s) => s.phase)
  useEffect(() => {
    if (!graphId || phase !== 'ready') return
    let live = true
    useViewletStore.setState({ graphId })
    loadPrefs(graphId)
      .then((p) => {
        if (!live) return
        useViewletStore.setState({ views: Array.isArray(p.views) ? p.views : [] })
        if (p.viewlet) void setViewlet(p.viewlet, false)
      })
      .catch(() => undefined)
    let timer: ReturnType<typeof setTimeout> | null = null
    const later = () => {
      if (!useViewletStore.getState().active) return
      if (timer) clearTimeout(timer)
      timer = setTimeout(() => void recompute(), RECOMPUTE_DELAY_MS)
    }
    const offGraph = useGraphStore.subscribe((s, prev) => {
      if (s.entityCount !== prev.entityCount || s.linkCount !== prev.linkCount) later()
    })
    const offView = useViewStore.subscribe((s, prev) => {
      if (s.hidden !== prev.hidden) later()
    })
    // la rampa depende del tema: al cambiarlo, se recolorea en el acto
    const offTheme = useTheme.subscribe((s, prev) => {
      if (s.theme !== prev.theme && useViewletStore.getState().active) void recompute()
    })
    return () => {
      live = false
      if (timer) clearTimeout(timer)
      offGraph()
      offView()
      offTheme()
      forgetPrefs()
      resetViewlets()
    }
  }, [graphId, phase])
}
