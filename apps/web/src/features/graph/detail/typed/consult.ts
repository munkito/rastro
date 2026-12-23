import type { TransformInfo } from '../../../transforms/api'
import { quotaSpent } from '../../../transforms/TransformMenu'

/** El listado lleva `has_api_key` y `optional_api_key` desde F6c (D4); con un servidor antiguo valen `undefined`. */
export type ConsultInfo = TransformInfo & { has_api_key?: boolean; optional_api_key?: string | null }

export type Blocked = 'no_key' | 'quota' | 'contact_email'

export interface Candidate {
  t: ConsultInfo
  blocked: Blocked | null
  /** Gasta cuota de la fuente: clave obligatoria, u opcional y el usuario la tiene (como `confirm.spends_key`). */
  spends: boolean
  disclaimerPending: boolean
}

/** Qué transforms de `from` se pueden consultar para esta entidad, y por qué no los demás (F6c-02, D4). */
export function candidates(list: ConsultInfo[], from: string[]): Candidate[] {
  const want = new Set(from)
  return list
    .filter((t) => want.has(t.id))
    .map((t) => {
      const blocked: Blocked | null =
        t.requires_api_key && t.has_api_key === false
          ? 'no_key'
          : quotaSpent(t)
            ? 'quota'
            : t.contact_email_missing
              ? 'contact_email'
              : null
      return {
        t,
        blocked,
        spends: Boolean(t.requires_api_key) || Boolean(t.optional_api_key && t.has_api_key),
        disclaimerPending: Boolean(t.disclaimer) && !t.disclaimer_accepted,
      }
    })
    .sort((a, b) => a.t.display_name.localeCompare(b.t.display_name))
}

/** Marcados al abrir: los que se pueden lanzar y no tratan datos personales (esos, solo si la persona los marca). */
export const preselected = (cs: Candidate[]) => new Set(cs.filter((c) => !c.blocked && !c.t.personal_data).map((c) => c.t.id))
