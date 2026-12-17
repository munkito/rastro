import type { Case, CaseInput, LegalBasis } from '@/lib/types'
import { LEGAL_BASES } from '@/lib/types'

export interface CaseFormValues {
  name: string
  description: string
  purpose: string
  legal_basis: LegalBasis | ''
  balancing_text: string
  review_date: string
  retention_until: string
  tags: string
}

export type CaseErrors = Partial<Record<keyof CaseFormValues, string>>

export const emptyCase: CaseFormValues = {
  name: '',
  description: '',
  purpose: '',
  legal_basis: '',
  balancing_text: '',
  review_date: '',
  retention_until: '',
  tags: '',
}

export function fromCase(c: Case): CaseFormValues {
  return {
    name: c.name,
    description: c.description ?? '',
    purpose: c.purpose,
    legal_basis: c.legal_basis,
    balancing_text: c.balancing_text ?? '',
    review_date: c.review_date ?? '',
    retention_until: c.retention_until,
    tags: c.tags.join(', '),
  }
}

export function parseTags(text: string): string[] {
  return text
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
}

/** Fecha local de hoy como YYYY-MM-DD. */
export function todayISO(now: Date = new Date()): string {
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${m}-${d}`
}

/** Mismas reglas que el contrato de la API. Los valores devueltos son claves i18n. */
export function validateCase(v: CaseFormValues, today: string = todayISO()): CaseErrors {
  const e: CaseErrors = {}
  const name = v.name.trim()
  if (name.length < 1 || name.length > 200) e.name = 'cases.validation.name'
  const purpose = v.purpose.trim()
  if (purpose.length < 10 || purpose.length > 2000) e.purpose = 'cases.validation.purpose'
  if (!v.legal_basis || !LEGAL_BASES.includes(v.legal_basis)) e.legal_basis = 'cases.validation.legal_basis'
  if (v.legal_basis === 'legitimate_interest' && v.balancing_text.trim().length < 50) {
    e.balancing_text = 'cases.validation.balancing'
  }
  if (!v.retention_until) e.retention_until = 'cases.validation.retention_required'
  else if (v.retention_until <= today) e.retention_until = 'cases.validation.retention_future'
  const tags = parseTags(v.tags)
  if (tags.length > 20 || tags.some((t) => t.length > 50)) e.tags = 'cases.validation.tags'
  return e
}

/** Clave i18n del texto traducido para un error del servidor en `field`. */
export function serverIssueKey(field: string): string {
  const map: Record<string, string> = {
    name: 'cases.validation.name',
    purpose: 'cases.validation.purpose',
    legal_basis: 'cases.validation.legal_basis',
    balancing_text: 'cases.validation.balancing',
    retention_until: 'cases.validation.retention_future',
    tags: 'cases.validation.tags',
  }
  return map[field] ?? 'errors.validation'
}

export function toInput(v: CaseFormValues): CaseInput {
  return {
    name: v.name.trim(),
    description: v.description.trim(),
    purpose: v.purpose.trim(),
    legal_basis: v.legal_basis as LegalBasis,
    balancing_text: v.legal_basis === 'legitimate_interest' ? v.balancing_text.trim() : null,
    review_date: v.review_date || null,
    retention_until: v.retention_until,
    tags: parseTags(v.tags),
  }
}
