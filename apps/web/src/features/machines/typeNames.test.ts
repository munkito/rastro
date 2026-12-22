import { describe, expect, it } from 'vitest'
import i18n from '@/i18n'
import en from '@/i18n/machines/en.json'
import es from '@/i18n/machines/es.json'
import { ENTITY_TYPE_IDS } from '@/lib/catalog.generated'
import './texts'
import { typeInSentence } from './typeNames'

describe('nombre de un tipo dentro de una frase («Seleccionar nombres DNS»)', () => {
  it('usa el plural en minúscula de los tipos del núcleo', () => {
    expect(typeInSentence(i18n.getFixedT('es'), 'rastro.DNSName', 'Nombre DNS')).toBe('nombres DNS')
    expect(typeInSentence(i18n.getFixedT('en'), 'rastro.DNSName', 'DNS name')).toBe('DNS names')
    expect(i18n.getFixedT('es')('machines.kind.select_type', { type: typeInSentence(i18n.getFixedT('es'), 'rastro.DNSName', 'Nombre DNS') })).toBe('Seleccionar nombres DNS')
  })

  it('cada tipo del catálogo tiene plural en es y en', () => {
    const miss = (d: { type_plural: { rastro: Record<string, string> } }) => ENTITY_TYPE_IDS.filter((id) => !d.type_plural.rastro[id.replace(/^rastro\./, '')])
    expect(miss(es)).toEqual([])
    expect(miss(en)).toEqual([])
  })

  it('un tipo de otro paquete usa su nombre del catálogo con la inicial en minúscula, sin romper siglas', () => {
    expect(typeInSentence(i18n.getFixedT('es'), 'acme.Ticket', 'Incidencia')).toBe('incidencia')
    expect(typeInSentence(i18n.getFixedT('es'), 'acme.Url', 'URL interna')).toBe('URL interna')
    expect(typeInSentence(i18n.getFixedT('es'), 'acme.X', '')).toBe('acme.X')
  })
})
