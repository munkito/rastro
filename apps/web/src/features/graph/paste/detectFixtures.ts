import type { EntityType } from '@/lib/catalog.generated'

// Expresiones copiadas de plugins/core/entities/*.yaml (las que usa el catálogo real).
const R = {
  domain: '^(?=.{1,254}$)(?:[A-Za-z0-9](?:[A-Za-z0-9\\-]{0,61}[A-Za-z0-9])?\\.)+(?:[A-Za-z]{2,63}|xn--[A-Za-z0-9\\-]{1,59})\\.?$',
  ipv4: '^(?:(?:25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])\\.){3}(?:25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])$',
  ipv6: '^(?:(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}|(?:[0-9A-Fa-f]{1,4}:){1,7}:|(?:[0-9A-Fa-f]{1,4}:){1,6}:[0-9A-Fa-f]{1,4}|::(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4}){0,6})?)$',
  email: '^[A-Za-z0-9._%+\\-]+@[A-Za-z0-9\\-]+(?:\\.[A-Za-z0-9\\-]+)*\\.[A-Za-z]{2,63}$',
  url: '^(?:https?|ftp)://[^\\s/?#]+(?:[/?#]\\S*)?$',
  md5: '^[A-Fa-f0-9]{32}$',
  sha256: '^[A-Fa-f0-9]{64}$',
  phone: '^(?:\\+[0-9][0-9 ()\\-]{5,18}[0-9]|[0-9]{9,15}|(?:[0-9]{2,4} ){2,4}[0-9]{2,4})$',
}

const base = {
  base: null, ancestors: [], value_property: 'value', display_property: 'value', normalizer: 'lower', properties: [],
  category: 'infrastructure', display_name_en: '', sample_value: 'x', icon: 'x',
} as const

const t = (id: string, name: string, regex: string | null, priority: number, extra: Partial<EntityType> = {}) =>
  ({ ...base, id, display_name: name, display_name_en: name, regex_detect: regex, detect_priority: priority, ...extra }) as unknown as EntityType

export const DETECT_TYPES: EntityType[] = [
  t('rastro.Domain', 'Dominio', R.domain, 30),
  t('rastro.IPv4Address', 'Dirección IPv4', R.ipv4, 65),
  t('rastro.IPv6Address', 'Dirección IPv6', R.ipv6, 70),
  t('rastro.EmailAddress', 'Correo', R.email, 88, { category: 'personal' }),
  t('rastro.URL', 'URL', R.url, 90),
  t('rastro.MD5Hash', 'MD5', R.md5, 73, { category: 'security' }),
  t('rastro.SHA256Hash', 'SHA-256', R.sha256, 75, { category: 'security' }),
  t('rastro.PhoneNumber', 'Teléfono', R.phone, 50, { category: 'personal' }),
  t('rastro.Phrase', 'Frase', null, 0, { category: 'personal' }),
]
