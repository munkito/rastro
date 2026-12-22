import i18n from 'i18next'
import { describe, expect, it } from 'vitest'
import '@/i18n'
import './texts'
import type { AppNotification } from './api'
import { notificationText } from './describe'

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
