import { describe, expect, it } from 'vitest'
import en from '@/i18n/en.json'
import es from '@/i18n/es.json'
import { buildActions } from './useGraphShortcuts'
import { eventCombo, formatCombo, inCanvas, isTypingTarget, SHORTCUTS, shortcutFor } from './shortcuts'

const key = (k: string, o: Partial<KeyboardEventInit> = {}) => new KeyboardEvent('keydown', { key: k, ...o })

describe('registro de atajos', () => {
  it('no hay dos atajos con el mismo combo ni el mismo id', () => {
    const combos = SHORTCUTS.flatMap((s) => s.combos)
    expect(new Set(combos).size).toBe(combos.length)
    expect(new Set(SHORTCUTS.map((s) => s.id)).size).toBe(SHORTCUTS.length)
  })

  it('cada atajo tiene texto en español e inglés', () => {
    for (const s of SHORTCUTS) {
      expect(es.graph.shortcuts[s.id], s.id).toBeTruthy()
      expect(en.graph.shortcuts[s.id], s.id).toBeTruthy()
    }
  })

  it('cada atajo tiene acción, salvo Ctrl+V que atiende el evento paste', () => {
    const noop = () => undefined
    const acts = buildActions({ api: () => null, toggleList: noop, toggleDetail: noop, togglePalette: noop, openHelp: noop, openPaste: noop })
    expect(SHORTCUTS.filter((s) => !acts[s.id]).map((s) => s.id)).toEqual(['paste'])
  })

  it('normaliza los eventos', () => {
    expect(eventCombo(key('?', { shiftKey: true }))).toBe('?')
    expect(eventCombo(key('A', { ctrlKey: true }))).toBe('mod+a')
    expect(eventCombo(key('Z', { metaKey: true, shiftKey: true }))).toBe('mod+shift+z')
    expect(shortcutFor(key('y', { ctrlKey: true }))?.id).toBe('redo')
    expect(shortcutFor(key('Z', { ctrlKey: true, shiftKey: true }))?.id).toBe('redo')
    expect(shortcutFor(key('F', { shiftKey: true }))?.id).toBe('fit')
    expect(shortcutFor(key('f'))?.id).toBe('center')
    expect(shortcutFor(key('q'))).toBeUndefined()
    expect(formatCombo('mod+shift+z', 'es')).toBe('Ctrl+Mayús+Z')
    expect(formatCombo('delete', 'en')).toBe('Del')
  })

  it('no actúa al escribir en un campo ni dentro de un diálogo', () => {
    const input = document.createElement('input')
    const dlg = document.createElement('div')
    dlg.setAttribute('role', 'dialog')
    const btn = document.createElement('button')
    dlg.append(btn)
    expect(isTypingTarget(input)).toBe(true)
    expect(isTypingTarget(btn)).toBe(true)
    expect(isTypingTarget(document.createElement('button'))).toBe(false)
    const c = document.createElement('div')
    c.setAttribute('data-graph-canvas', '')
    expect(inCanvas(c)).toBe(true)
    expect(inCanvas(document.createElement('div'))).toBe(false)
  })
})
