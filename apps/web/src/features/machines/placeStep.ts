import { canvasView } from '@/features/analysis/actions'
import { runLayout } from '@/features/analysis/runLayout'
import { useViewStore } from '@/features/analysis/viewStore'
import { useGraphStore } from '@/features/graph/store'
import { placeImported } from '@/features/importexport/placeImported'

/**
 * Tras un paso de machine: trae lo que aplicó al grafo y coloca las entidades nuevas con la misma colocación que
 * la importación de F4a (cada una junto a su par enlazado, el bloque a la derecha de lo que había y con sitio para
 * las etiquetas). Sin motor, sin entidades o con un layout que falla, no hace nada: se quedan donde las puso el servidor.
 */
export async function placeStepResults(ids: readonly string[]): Promise<void> {
  const st = useGraphStore.getState()
  const engine = st.engine
  if (!engine || !ids.length) return
  await st.refreshFromServer()
  if (useGraphStore.getState().engine !== engine) return
  const present = ids.filter((id) => engine.model.entities.has(id))
  if (!present.length) return
  try {
    await placeImported(engine, present, useViewStore.getState().hidden, (req) => runLayout(req).result, canvasView())
  } catch {
    /* sin colocar, el grafo se ve igual */
  }
}
