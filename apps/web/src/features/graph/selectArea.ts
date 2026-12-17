import type Graph from 'graphology'
import { SpatialGrid } from './sync/spatial'
import type { Pt } from './sync/spatial'

function grid(graph: Graph): SpatialGrid {
  const pts: { id: string; x: number; y: number }[] = []
  graph.forEachNode((id, a) => pts.push({ id, x: a.x as number, y: a.y as number }))
  return new SpatialGrid(pts)
}

/** Nodos dentro de un polígono en coordenadas del grafo. Se calcula al soltar, no en cada movimiento. */
export const selectInPolygon = (graph: Graph, poly: Pt[]): string[] => grid(graph).queryPolygon(poly)

export const selectInRect = (graph: Graph, a: Pt, b: Pt): string[] => grid(graph).queryRect(a.x, a.y, b.x, b.y)
