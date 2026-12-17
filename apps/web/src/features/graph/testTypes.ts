import type { EntityType } from '@/lib/catalog.generated'

const base = { base: null, ancestors: [], value_property: 'value', display_property: 'value', normalizer: 'lower', properties: [], regex_detect: null, detect_priority: 0 } as const

export const TYPES = [
  { ...base, id: 'rastro.Domain', display_name: 'Dominio', display_name_en: 'Domain', category: 'infrastructure', sample_value: 'ejemplo.com', icon: 'rastro.Domain' },
  { ...base, id: 'rastro.IPv4Address', display_name: 'Dirección IPv4', display_name_en: 'IPv4 address', category: 'infrastructure', sample_value: '192.0.2.1', icon: 'rastro.IPv4Address' },
  { ...base, id: 'rastro.Person', display_name: 'Persona', display_name_en: 'Person', category: 'personal', sample_value: 'Ana Pérez', icon: 'rastro.Person' },
] as unknown as EntityType[]
