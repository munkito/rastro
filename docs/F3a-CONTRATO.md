# Contrato público de features/analysis (F3a)

Firmas exportadas, para pruebas de caja negra. Ojo: `useGraphStore.getState().undo()` no se espera; en pruebas, `await engine.undo()` y luego `await engine.drain()`. Generado de los .ts el 2026-12-19; la verdad es el código.

## relations.ts
```ts
export interface RelLink {
  id: string
  source_id: string
  target_id: string
  direction: string
}
export interface RelIndex {
  /** padre → hijos */
  down: Map<string, Step[]>
  /** hijo → padres */
  up: Map<string, Step[]>
  /** sin dirección */
  any: Map<string, Step[]>
}
export function buildIndex(links: Iterable<RelLink>): RelIndex
export const parents = (idx: RelIndex, ids: Iterable<string>) => oneStep(idx.up, ids)
export const children = (idx: RelIndex, ids: Iterable<string>) => oneStep(idx.down, ids)
export function neighbors(idx: RelIndex, ids: Iterable<string>, hops: number): Set<string>
export function sameType(typeOf: ReadonlyMap<string, string>, ids: Iterable<string>): Set<string>
export function invert(all: Iterable<string>, ids: Iterable<string>): Set<string>
export interface Path {
  nodes: string[]
  links: string[]
}
export function shortestPath(idx: RelIndex, from: string, to: string, opts: { directed?: boolean } = {}): Path | null
```

## filter.ts
```ts
export interface FilterEntity {
  id: string
  type_id: string
  value: string
  properties: Record<string, unknown>
  bookmark: string | null
  weight: number
  provenance?: unknown[]
}
export type PropOp = 'eq' | 'ne' | 'contains' | 'regex' | 'gt' | 'lt' | 'between'
export type Cond =
  | { kind: 'type'; types: string[] }
  | { kind: 'prop'; name: string; op: PropOp; value: string; value2?: string }
  | { kind: 'bookmark'; colors: (string | null)[] }
  | { kind: 'weight'; min?: number; max?: number }
  | { kind: 'transform'; ids: string[] }
  | { kind: 'provDate'; from?: string; to?: string }
export interface Filter {
  mode: 'and' | 'or'
  conds: Cond[]
}
export type FilterError = { index: number; code: 'regex_invalid' | 'regex_long' | 'number_invalid' | 'date_invalid' }
export type Compiled = { ok: true; test: (e: FilterEntity) => boolean } | { ok: false; error: FilterError }
export const MAX_REGEX = 200
export const REGEX_SCAN = 2048
export const norm = (s: string) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
export function compileFilter(f: Filter): Compiled
export function matchIds(entities: Iterable<FilterEntity>, test: (e: FilterEntity) => boolean): string[]
export function searchGraph(entities: Iterable<FilterEntity>, query: string): string[]
```

## layouts.ts
```ts
export interface LayoutNode {
  id: string
  x: number
  y: number
  type: string
  value: string
  pinned: boolean
}
export interface LayoutEdge {
  source: string
  target: string
}
export type Positions = Map<string, { x: number; y: number }>
export const SPACING = 70
export function centroid(nodes: Iterable<{ x: number; y: number }>): { x: number; y: number }
export function recenter(pos: Positions, to: { x: number; y: number }): Positions
export function circular(nodes: LayoutNode[]): Positions
export function blockByType(nodes: LayoutNode[]): Positions
export function changedPositions(nodes: LayoutNode[], pos: Positions): { id: string; x: number; y: number }[]
```

## layoutCompute.ts
```ts
export type LayoutKind = 'organic' | 'hierarchical' | 'orthogonal' | 'circular' | 'block'
export type Direction = 'DOWN' | 'UP' | 'RIGHT' | 'LEFT'
export interface LayoutRequest {
  kind: LayoutKind
  nodes: LayoutNode[]
  edges: LayoutEdge[]
  direction?: Direction
}
export const ELK_MAX_NODES = 5000
export const FA2_STEP = 20
export const FA2_MAX_ITERATIONS = 600
export class LayoutError extends Error {
export async function organic(nodes: LayoutNode[], edges: LayoutEdge[], onStep: (done: number) => boolean | Promise<boolean> = () => true): Promise<Positions>
export async function layered(nodes: LayoutNode[], edges: LayoutEdge[], direction: Direction, orthogonal: boolean): Promise<Positions>
export async function computeLayout(req: LayoutRequest, onStep?: (done: number) => boolean | Promise<boolean>): Promise<Positions>
```

## applyLayout.ts
```ts
export const MOVES_PER_OP = 5000
export function layoutInput(model: GraphModel, ids: readonly string[] | null, hidden: ReadonlySet<string>): { nodes: LayoutNode[]; edges: LayoutEdge[] }
export function moveBodies(nodes: LayoutNode[], pos: Positions): OpBody[]
```

## viewStore.ts
```ts
export type MarkReason = 'path' | 'search' | 'filter'
export interface Marked {
  reason: MarkReason
  nodes: string[]
  links: string[]
}
export interface ViewStore {
  hidden: ReadonlySet<string>
  marked: Marked | null
  hide(ids: Iterable<string>): void
  /** Deja visibles solo `keep`: oculta el resto de `all`. */
  isolate(all: Iterable<string>, keep: Iterable<string>): void
  showAll(): void
  mark(m: Marked | null): void
  reset(): void
}
export const useViewStore = create<ViewStore>((set, get) => ({
```

## actions.ts
```ts
export type RelationKind = 'parents' | 'children' | 'neighbors' | 'sameType' | 'invert'
export function selectRelation(kind: RelationKind, hops = 1): number
export function markPath(directed: boolean): number | null
export const hideSelection = () => {
export const isolateSelection = () => {
export const showAll = () => useViewStore.getState().showAll()
export const clearMark = () => useViewStore.getState().mark(null)
export function search(q: string): string[]
export type FilterAction = 'mark' | 'select' | 'isolate'
export function applyFilter(f: Filter, action: FilterAction): { ok: true; count: number } | { ok: false; error: FilterError }
export interface LayoutState {
  job: { kind: LayoutKind; done: number; stop: () => void } | null
  error: LayoutErrorCode | null
  last: { kind: LayoutKind; moved: number } | null
}
export const useLayoutStore = create<LayoutState>(() => ({ job: null, error: null, last: null }))
export async function layout(kind: LayoutKind, direction?: Direction): Promise<void>
```

## filterDraft.ts
```ts
export type CondKind = Cond['kind']
export interface DraftCond {
  kind: CondKind
  /** tipo, color de marcador («none» = sin marcador) o id de transform, según el `kind` */
  choice: string
  name: string
  op: PropOp
  value: string
  value2: string
}
export interface Draft {
  mode: 'and' | 'or'
  conds: DraftCond[]
}
export const newCond = (kind: CondKind = 'type', choice = ''): DraftCond => ({ kind, choice, name: 'value', op: 'contains', value: '', value2: '' })
export function toFilter(d: Draft): Filter
export function transformIds(entities: Iterable<{ provenance?: unknown[] }>): string[]
```

