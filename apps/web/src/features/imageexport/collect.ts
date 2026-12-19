import type { GraphSigma } from '../graph/sigmaConfig'
import type { RawEdge, RawScene, SceneNode, ImageScope } from './scene'

/** Cámara de reposo (1 unidad del grafo = 1 px): «grafo entero» se mide con ella sin mover la del usuario. */
const REST = { x: 0.5, y: 0.5, ratio: 1, angle: 0 }

export interface Collected {
  raw: Omit<RawScene, 'legend'>
  viewport: { width: number; height: number }
  /** Tipo de cada entidad visible, para la leyenda. */
  typeIds: string[]
  /** Icono de cada tipo visible. */
  iconOf: Record<string, string>
}

/**
 * Lee de sigma lo que se ve ahora (lo oculto, filtrado o plegado en una colección se queda fuera), con
 * sus posiciones en px: con la cámara del usuario («lo que se ve») o con la de reposo («grafo entero»).
 */
export function collectFromSigma(
  sigma: GraphSigma,
  scope: ImageScope,
  typeOf: (id: string) => string | undefined,
  /** Solo estas entidades (el informe de una selección no enseña el resto). */
  only?: ReadonlySet<string>,
): Collected {
  const g = sigma.getGraph()
  const override = scope === 'graph' ? { cameraState: REST } : undefined
  const ratio = scope === 'graph' ? 1 : sigma.getCamera().getState().ratio
  const nodes: SceneNode[] = []
  const typeIds: string[] = []
  const iconOf: Record<string, string> = {}
  const shown = new Set<string>()
  g.forEachNode((id, a) => {
    const d = sigma.getNodeDisplayData(id)
    if (!d || d.visibility === 'hidden' || (only && !only.has(id))) return
    const p = sigma.graphToViewport({ x: a.x as number, y: a.y as number }, override)
    shown.add(id)
    const ty = typeOf(id)
    if (ty) typeIds.push(ty)
    if (ty && typeof a.image === 'string' && a.image) iconOf[ty] = a.image
    nodes.push({
      id,
      x: p.x,
      y: p.y,
      r: sigma.scaleSize(d.size, ratio),
      color: d.color,
      label: d.label ?? '',
      icon: typeof a.image === 'string' ? a.image : '',
      opacity: d.opacity ?? 1,
      ...(typeof a.ring === 'string' ? { ring: a.ring } : {}),
    })
  })
  const edges: RawEdge[] = []
  g.forEachEdge((id, a, source, target) => {
    if (!shown.has(source) || !shown.has(target)) return
    const d = sigma.getEdgeDisplayData(id)
    if (!d || d.visibility === 'hidden') return
    // el color neutro lo pone el tema de la imagen; el propio del enlace se respeta
    edges.push({ source, target, color: typeof a.color === 'string' ? a.color : '', width: d.size, head: a.head === 'arrow', tail: a.tail === 'arrow' })
  })
  return { raw: { nodes, edges }, viewport: sigma.getDimensions(), typeIds, iconOf }
}
