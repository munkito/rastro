import { canvasView } from '../analysis/actions'
import { runLayout } from '../analysis/runLayout'
import { useViewStore } from '../analysis/viewStore'
import { useGraphStore } from '../graph/store'
import { invertEffects } from '../graph/sync/invert'
import { opDelete, opMove, opRestore } from '../graph/sync/ops'
import type { OpBody } from '../graph/sync/types'
import { fetchOpsRange } from './api'
import { createdIds, placeImported } from './placeImported'
import type { ImportJob } from './types'

/** Elementos por operación al deshacer: una importación de 100.000 entidades no cabe en un cuerpo de 5 MiB. */
const CHUNK = 2000

const chunks = <T>(xs: T[]): T[][] => Array.from({ length: Math.ceil(xs.length / CHUNK) }, (_, i) => xs.slice(i * CHUNK, (i + 1) * CHUNK))

/** Parte las operaciones de borrado, restauración y movimiento en trozos, sin cambiar el orden entre ellas. */
export function splitInverse(ops: OpBody[]): OpBody[] {
  return ops.flatMap((op): OpBody[] => {
    switch (op.type) {
      case 'delete': {
        const { entity_ids: e, link_ids: l } = op.payload
        if (e.length <= CHUNK && l.length <= CHUNK) return [op]
        return [...chunks(l).map((c) => opDelete([], c)), ...chunks(e).map((c) => opDelete(c, []))]
      }
      case 'restore': {
        const { entities: e, links: l } = op.payload
        if (e.length <= CHUNK && l.length <= CHUNK) return [op]
        return [...chunks(e).map((c) => opRestore(c, [])), ...chunks(l).map((c) => opRestore([], c))]
      }
      case 'move':
        return op.payload.positions.length <= CHUNK ? [op] : chunks(op.payload.positions).map((c) => opMove(c))
      default:
        return [op]
    }
  })
}

/** Lo que deshace una importación entera: la inversa de sus operaciones `seq_from..seq_to`, en una sola acción. */
export async function importInverse(job: Pick<ImportJob, 'graph_id' | 'seq_from' | 'seq_to'>): Promise<OpBody[]> {
  if (job.seq_from === null || job.seq_to === null || job.seq_to < job.seq_from) return []
  const ops = await fetchOpsRange(job.graph_id, job.seq_from, job.seq_to)
  return splitInverse(invertEffects(ops.flatMap((o) => o.effects)))
}

/**
 * Tras importar en el grafo abierto: trae lo importado y apila **una** entrada en deshacer. Devuelve si
 * quedó apilada (si la lectura falla, el grafo se ve igual, pero no se puede deshacer de una vez).
 */
export async function applyImportToOpenGraph(job: ImportJob): Promise<boolean> {
  const st = useGraphStore.getState()
  const engine = st.engine
  if (!engine) return false
  await st.refreshFromServer()
  try {
    const inverse = await importInverse(job)
    if (useGraphStore.getState().engine !== engine || !inverse.length) return false
    // primero se apila la importación (lo que el usuario haga mientras se coloca va encima) y luego se coloca, sin
    // deshacer propio: un «Deshacer» lo quita todo. Si ya se deshizo, no queda nada que mover.
    engine.pushExternalUndo(inverse)
    await placeImported(engine, createdIds(inverse), useViewStore.getState().hidden, (req) => runLayout(req).result, canvasView())
    if (useGraphStore.getState().engine !== engine) return true
    // y se encuadra todo, para ver lo importado con sus etiquetas (se haya movido o no)
    useGraphStore.setState((s) => ({ fitRequest: s.fitRequest + 1 }))
    return true
  } catch {
    return false
  }
}
