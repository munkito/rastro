/** Tipos del contrato de la API del grafo (docs/api/F1.md §2 y §3). */

export interface Overlay {
  kind: 'color' | 'text' | 'image'
  position: string
  value: string
}

export interface Entity {
  id: string
  type_id: string
  value: string
  value_norm?: string
  properties: Record<string, unknown>
  display_overrides: Record<string, unknown>
  weight: number
  bookmark: string | null
  note: string
  overlays: Overlay[]
  pinned: boolean
  x: number
  y: number
  created_by?: string
  created_at?: string
  updated_at?: string
  provenance?: unknown[]
  /** Solo en el cliente: alta o cambio de valor o tipo aún sin confirmar por el servidor (ADR 0002). */
  provisional?: boolean
}

export interface Link {
  id: string
  source_id: string
  target_id: string
  label: string
  properties: Record<string, unknown>
  direction: string
  style: string
  thickness: number
  color: string | null
  count: number
  manual?: boolean
  provenance?: unknown[]
}

export type Effect =
  | { kind: 'entity_upsert'; entity: Entity; before: Entity | null }
  /** Solo cambia la posición (operación `move`): sin la entidad entera, que pesaría ≈ 8 veces más. */
  | { kind: 'entity_move'; id: string; x: number; y: number; before: { x: number; y: number } }
  | { kind: 'entity_delete'; id: string; before: Entity }
  | { kind: 'link_upsert'; link: Link; before: Link | null }
  | { kind: 'link_delete'; id: string; before: Link }
  | { kind: 'id_map'; tmp_id: string; id: string; merged: boolean }

export interface NewEntity {
  tmp_id: string
  type_id: string
  value: string
  properties?: Record<string, unknown>
  x?: number
  y?: number
  note?: string
  weight?: number
  bookmark?: string | null
}

export interface NewLink {
  tmp_id: string
  source_id: string
  target_id: string
  label?: string
  direction?: string
  style?: string
  thickness?: number
  color?: string | null
  properties?: Record<string, unknown>
}

export type EntityField =
  | 'value'
  | 'type_id'
  | 'properties'
  | 'display_overrides'
  | 'weight'
  | 'bookmark'
  | 'note'
  | 'overlays'
  | 'pinned'

export type LinkField = 'label' | 'direction' | 'style' | 'thickness' | 'color' | 'properties'

/** Una operación sin identificador: se le pone un op_id (UUIDv7) al enviarla. */
export type OpBody =
  | { type: 'add_entities'; payload: { entities: NewEntity[] } }
  | { type: 'update_entity'; payload: { id: string; set: Partial<Pick<Entity, EntityField>> } }
  | { type: 'delete'; payload: { entity_ids: string[]; link_ids: string[] } }
  | { type: 'add_links'; payload: { links: NewLink[] } }
  | { type: 'update_link'; payload: { id: string; set: Partial<Pick<Link, LinkField>> } }
  | { type: 'move'; payload: { positions: { id: string; x: number; y: number }[] } }
  | { type: 'restore'; payload: { entities: Entity[]; links: Link[] } }

export type Op = OpBody & { op_id: string }

export interface OpResult {
  op_id: string
  seq: number
  effects: Effect[]
}

export interface CommittedOp {
  seq: number
  op_id: string
  type: string
  payload: unknown
  effects: Effect[]
  author?: string
  author_kind?: string
  created_at?: string
}

export interface GraphState {
  version: number
  entities: Entity[]
  links: Link[]
}

export type PostOutcome =
  | { kind: 'ok'; version: number; results: OpResult[] }
  | { kind: 'conflict'; version: number; ops: CommittedOp[] }
  /** 422: ninguna se aplicó. `index` es la posición de la operación no válida (-1 si no se sabe). */
  | { kind: 'invalid'; index: number; message: string; code?: string }
  /** Red caída o 5xx: se reintenta con el mismo op_id. */
  | { kind: 'retry' }
  /** 401, 403, 404, cuota…: no se reintenta. */
  | { kind: 'fatal'; code: string }

export interface Transport {
  getState(): Promise<GraphState>
  postOps(baseVersion: number, ops: Op[]): Promise<PostOutcome>
  /** Operaciones confirmadas posteriores a `since` (todas las páginas), p. ej. las de un transform. */
  getOps?(since: number): Promise<{ version: number; ops: CommittedOp[] }>
}
