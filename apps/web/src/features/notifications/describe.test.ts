import i18n from 'i18next'
import { describe, expect, it } from 'vitest'
import '@/i18n'
import './texts'
import type { AppNotification } from './api'
import { notificationAction, notificationLink, notificationText } from './describe'

const n = (payload: Record<string, unknown>): AppNotification => ({ id: 'n1', kind: 'agent_request', payload, read_at: null, created_at: '2026-12-21T10:00:00Z' }) as unknown as AppNotification

describe('aviso agent_request (F11/F14)', () => {
  it('escapa los caracteres ocultos del nombre de la transform', () => {
    const t = i18n.getFixedT('es')
    const txt = notificationText(t, n({ kind: 'transform', transform_name: 'DNS\u202Ereverso', entity_count: 2 }), () => '')
    expect(txt).toContain('DNS<U+202E>reverso')
    expect(txt).not.toMatch(/[\u202A-\u202E]/)
  })

  it('escapa también el nombre de la machine', () => {
    const t = i18n.getFixedT('es')
    const txt = notificationText(t, n({ kind: 'machine', machine_ref: 'x', transform_name: 'M\u200Bx' }), () => '')
    expect(txt).toContain('M<U+200B>x')
  })
})

describe('aviso retention_warning (F8-02)', () => {
  const r = (payload: Record<string, unknown>): AppNotification => ({ id: 'n2', kind: 'retention_warning', payload, read_at: null, created_at: '2026-12-21T10:00:00Z' }) as unknown as AppNotification

  it('dice los días que quedan, la fecha y cuándo se purga, y enlaza al caso', () => {
    const t = i18n.getFixedT('es')
    const n = r({ case_id: 'c 1', days_left: 7, stage: 7, retention_until: '2027-01-08', purge_on: '2027-01-15' })
    const txt = notificationText(t, n, () => '')
    expect(txt).toContain('7 días')
    expect(txt).toContain('2027-01-08')
    expect(txt).toContain('2027-01-15')
    expect(notificationLink(n)).toBe('/cases/c%201')
    expect(notificationAction(n)).toBe('review') // abre el caso, no un grafo
  })

  it('el día que vence usa otro texto, y una fecha mal formada no se pinta', () => {
    const t = i18n.getFixedT('es')
    const txt = notificationText(t, r({ case_id: 'c1', days_left: 0, retention_until: '<b>x</b>', purge_on: '2027-01-15' }), () => '')
    expect(txt).toContain('ha vencido')
    expect(txt).not.toContain('<b>')
  })
})
