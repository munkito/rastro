import type Graph from 'graphology'
import { useEffect, useRef, type RefObject } from 'react'
import type { GraphSigma } from '../graph/sigmaConfig'
import { useViewStore } from './viewStore'

/** Enlaces que tocan algún nodo de `nodes`. */
function edgesOf(graph: Graph, nodes: Iterable<string>): string[] {
  const out = new Set<string>()
  for (const n of nodes) if (graph.hasNode(n)) for (const e of graph.edges(n)) out.add(e)
  return [...out]
}

/**
 * Lleva lo oculto y lo marcado de la vista (viewStore) a los estados de sigma `isHidden` e
 * `isMarked`, tocando solo lo que cambia, como la selección en Canvas.
 */
export function useViewStates(sigmaRef: RefObject<GraphSigma | null>, graph: Graph): void {
  const hidden = useViewStore((s) => s.hidden)
  const marked = useViewStore((s) => s.marked)
  const shownHidden = useRef<{ nodes: string[]; edges: string[] }>({ nodes: [], edges: [] })
  const shownMark = useRef<{ nodes: string[]; edges: string[] }>({ nodes: [], edges: [] })

  useEffect(() => {
    const s = sigmaRef.current
    if (!s) return
    const prev = shownHidden.current
    const pn = prev.nodes.filter((id) => graph.hasNode(id))
    const pe = prev.edges.filter((id) => graph.hasEdge(id))
    if (pn.length) s.setNodesState(pn, { isHidden: false })
    if (pe.length) s.setEdgesState(pe, { isHidden: false })
    const nodes = [...hidden].filter((id) => graph.hasNode(id))
    const edges = edgesOf(graph, nodes)
    if (nodes.length) s.setNodesState(nodes, { isHidden: true })
    if (edges.length) s.setEdgesState(edges, { isHidden: true })
    shownHidden.current = { nodes, edges }
  }, [hidden, graph, sigmaRef])

  useEffect(() => {
    const s = sigmaRef.current
    if (!s) return
    const prev = shownMark.current
    const pn = prev.nodes.filter((id) => graph.hasNode(id))
    const pe = prev.edges.filter((id) => graph.hasEdge(id))
    if (pn.length) s.setNodesState(pn, { isMarked: false })
    if (pe.length) s.setEdgesState(pe, { isMarked: false })
    const nodes = (marked?.nodes ?? []).filter((id) => graph.hasNode(id))
    const edges = (marked?.links ?? []).filter((id) => graph.hasEdge(id))
    if (nodes.length) s.setNodesState(nodes, { isMarked: true })
    if (edges.length) s.setEdgesState(edges, { isMarked: true })
    shownMark.current = { nodes, edges }
  }, [marked, graph, sigmaRef])
}
