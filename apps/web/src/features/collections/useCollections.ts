import { useEffect } from 'react'
import { useViewStore } from '../analysis/viewStore'
import { useGraphStore } from '../graph/store'
import { onPrefsLoaded } from '../viewlets/prefs'
import { DEFAULT_THRESHOLD } from './compute'
import { isCollectionId } from './layer'
import { recomputeCollections, resetCollections, useCollections } from './store'

/** Espera tras un cambio del grafo antes de recalcular (plan de F3b, decisión 3). */
const RECOMPUTE_DELAY_MS = 500
/** Al mover entidades solo se recolocan los nodos de colección, antes. */
const REPOSITION_DELAY_MS = 120
/** Primer cálculo al abrir el grafo. */
const OPEN_DELAY_MS = 300

/** Mantiene las colecciones del grafo abierto al día: grafo, selección, lo oculto, lo fijado y las preferencias. */
export function useCollectionsSync(graphId: string): void {
  const phase = useGraphStore((s) => s.phase)
  useEffect(() => {
    if (!graphId || phase !== 'ready') return
    useCollections.setState({ graphId })
    let slow: ReturnType<typeof setTimeout> | null = null
    let fast: ReturnType<typeof setTimeout> | null = null
    const later = (ms = RECOMPUTE_DELAY_MS) => {
      if (slow) clearTimeout(slow)
      slow = setTimeout(() => ((slow = null), recomputeCollections()), ms)
    }
    const offPrefs = onPrefsLoaded((id, p) => {
      if (id !== graphId) return
      useCollections.setState({ threshold: p.collections?.threshold ?? DEFAULT_THRESHOLD, ungrouped: p.collections?.ungrouped ?? [] })
      later(OPEN_DELAY_MS)
    })
    const offGraph = useGraphStore.subscribe((s, prev) => {
      // la selección saca al instante de su colección a lo seleccionado (buscar, filtrar, camino…)
      if (s.selection !== prev.selection) return void later(0)
      if (s.entityCount !== prev.entityCount || s.linkCount !== prev.linkCount) later()
    })
    const offView = useViewStore.subscribe((s, prev) => {
      if (s.hidden !== prev.hidden) later(0)
    })
    // mover miembros (arrastrar, distribuir) recoloca su colección; fijar o soltar cambia quién se agrupa
    const graph = useGraphStore.getState().graph
    const onAttrs = ({ key, name }: { key: string; name?: string }) => {
      if (isCollectionId(key)) return
      if (name === 'pinned') return void later()
      if (fast) clearTimeout(fast)
      fast = setTimeout(() => ((fast = null), recomputeCollections()), REPOSITION_DELAY_MS)
    }
    const onAttrsAll = ({ key }: { key: string }) => onAttrs({ key })
    graph.on('nodeAttributesUpdated', onAttrsAll)
    // al abrir, después del primer dibujo: con 50.000 entidades el cálculo cuesta ≈ 0,3 s y no debe retrasar el grafo
    later(OPEN_DELAY_MS)
    return () => {
      if (slow) clearTimeout(slow)
      if (fast) clearTimeout(fast)
      offPrefs()
      offGraph()
      offView()
      graph.off('nodeAttributesUpdated', onAttrsAll)
      resetCollections()
    }
  }, [graphId, phase])
}
