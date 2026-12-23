import { isSafePattern } from './typed/safeRegex'
import type { EntityProperty } from '@/lib/catalog.generated'

/** Claves de `graph.validation.*`. */
export type Issue = 'required' | 'int' | 'float' | 'url' | 'email' | 'ip' | 'date' | 'datetime' | 'json' | 'pattern' | 'long'

export type Parsed = { ok: true; value: unknown } | { ok: false; error: Issue }

export const MAX_PROP_TEXT = 2048

const INT = /^[+-]?\d+$/
const FLOAT = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/
const IPV4 = /^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$/
const IPV6 = /^(?=.*:)[0-9a-fA-F:.]{2,45}$/

function scalar(type: string, v: string): Parsed {
  switch (type) {
    case 'int':
      return INT.test(v) ? { ok: true, value: Number(v) } : { ok: false, error: 'int' }
    case 'float':
      return FLOAT.test(v) ? { ok: true, value: Number(v) } : { ok: false, error: 'float' }
    case 'url':
      try {
        new URL(v)
        return { ok: true, value: v }
      } catch {
        return { ok: false, error: 'url' }
      }
    case 'email':
      return EMAIL.test(v) ? { ok: true, value: v } : { ok: false, error: 'email' }
    case 'ip':
      return IPV4.test(v) || (IPV6.test(v) && (v.match(/:/g)?.length ?? 0) >= 2) ? { ok: true, value: v } : { ok: false, error: 'ip' }
    case 'date':
      return /^\d{4}-\d{2}-\d{2}$/.test(v) && !Number.isNaN(Date.parse(v)) ? { ok: true, value: v } : { ok: false, error: 'date' }
    case 'datetime':
      return /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(v) && !Number.isNaN(Date.parse(v)) ? { ok: true, value: v } : { ok: false, error: 'datetime' }
    default:
      return { ok: true, value: v }
  }
}

const VALIDATION_LIMITS = { maxLen: 1024, maxVariable: Number.POSITIVE_INFINITY }

/**
 * Valida y convierte el texto de un campo según el tipo de propiedad del catálogo y su `validation`
 * (una expresión regular; ver `builtin`). Un campo vacío no obligatorio es válido y quita la propiedad
 * (`value: undefined`). El servidor repite la validación: esto solo evita viajes inútiles.
 */
export function parseProp(p: EntityProperty, raw: string, builtin = false): Parsed {
  const v = raw.trim()
  if (!v) return p.required ? { ok: false, error: 'required' } : { ok: true, value: undefined }
  if (v.length > MAX_PROP_TEXT && p.type !== 'json') return { ok: false, error: 'long' }
  // un `validation` de un paquete instalado puede tener retroceso exponencial: solo se aplica aquí si el tipo es del
  // catálogo propio (`builtin`) o la expresión pasa el subconjunto seguro; si no, valida solo el servidor, con RE2
  // (hallazgo F3 del escaneo de F6c)
  if (p.validation && (builtin || isSafePattern(p.validation, VALIDATION_LIMITS))) {
    try {
      if (!new RegExp(p.validation).test(v)) return { ok: false, error: 'pattern' }
    } catch {
      /* expresión inválida en el catálogo: no se aplica */
    }
  }
  if (p.type === 'json') {
    try {
      return { ok: true, value: JSON.parse(v) as unknown }
    } catch {
      return { ok: false, error: 'json' }
    }
  }
  if (p.type === 'string[]' || p.type === 'int[]') {
    const parts = v.split(',').map((x) => x.trim()).filter(Boolean)
    const out: unknown[] = []
    for (const part of parts) {
      const r = scalar(p.type === 'int[]' ? 'int' : 'string', part)
      if (!r.ok) return r
      out.push(r.value)
    }
    return { ok: true, value: out }
  }
  return scalar(p.type, v)
}

/** Texto con el que se muestra el valor actual de una propiedad. */
export function propText(v: unknown): string {
  if (v === undefined || v === null) return ''
  if (Array.isArray(v)) return v.join(', ')
  if (typeof v === 'object') return JSON.stringify(v)
  return String(v)
}
