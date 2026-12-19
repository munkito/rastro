import type Graph from 'graphology'
import { useEffect, useRef, type RefObject } from 'react'
import type { GraphSigma } from '../graph/sigmaConfig'
import { useCollections } from './store'

/** Oculta en sigma (estado `isCollapsed`) los miembros de las colecciones y sus enlaces, tocando solo lo que cambia. */
export function useCollectionStates(sigmaRef: RefObject<GraphSigma | null>, graph: Graph): void {
  const applied = useCollections((s) => s.applied)
  const shown = useRef<{ nodes: string[]; edges: string[] }>({ nodes: [], edges: [] })
  useEffect(() => {
    const s = sigmaRef.current
    if (!s) return
    const prev = shown.current
    const pn = prev.nodes.filter((id) => graph.hasNode(id) && !applied.members.has(id))
    const keep = new Set(applied.memberEdges)
    const pe = prev.edges.filter((id) => graph.hasEdge(id) && !keep.has(id))
    if (pn.length) s.setNodesState(pn, { isCollapsed: false })
    if (pe.length) s.setEdgesState(pe, { isCollapsed: false })
    const nodes = [...applied.members].filter((id) => graph.hasNode(id))
    const edges = applied.memberEdges.filter((id) => graph.hasEdge(id))
    if (nodes.length) s.setNodesState(nodes, { isCollapsed: true })
    if (edges.length) s.setEdgesState(edges, { isCollapsed: true })
    shown.current = { nodes, edges }
  }, [applied, graph, sigmaRef])
}
