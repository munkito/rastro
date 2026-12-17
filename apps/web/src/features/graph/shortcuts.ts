/**
 * Registro único de atajos (F1-16). La ayuda del diálogo `?`, el manejador de teclado y el test de
 * duplicados salen de esta lista. Un combo es `mod+shift+z`: `mod` es Ctrl o Cmd; la tecla va en
 * minúsculas. Los símbolos como `?` no llevan `shift` (ya lo implican).
 */
export type ShortcutId =
  | 'help'
  | 'selectAll'
  | 'paste'
  | 'pasteDialog'
  | 'delete'
  | 'clear'
  | 'edit'
  | 'undo'
  | 'redo'
  | 'center'
  | 'fit'
  | 'toggleList'
  | 'toggleDetail'
  | 'togglePalette'

/** `canvas`: solo con el foco en el lienzo (Intro sobre un botón no debe editar). */
export type Scope = 'global' | 'canvas'

export interface Shortcut {
  id: ShortcutId
  combos: readonly string[]
  scope: Scope
  /** Clave i18n: `graph.shortcuts.<id>`. */
  group: 'selection' | 'edit' | 'view' | 'help'
}

export const SHORTCUTS: readonly Shortcut[] = [
  { id: 'help', combos: ['?'], scope: 'global', group: 'help' },
  { id: 'selectAll', combos: ['mod+a'], scope: 'global', group: 'selection' },
  { id: 'clear', combos: ['escape'], scope: 'canvas', group: 'selection' },
  { id: 'edit', combos: ['enter', 'f2'], scope: 'canvas', group: 'edit' },
  { id: 'delete', combos: ['delete'], scope: 'global', group: 'edit' },
  // Ctrl+V lo recoge el evento `paste` del navegador (es el único que puede leer el portapapeles).
  { id: 'paste', combos: ['mod+v'], scope: 'global', group: 'edit' },
  { id: 'pasteDialog', combos: ['p'], scope: 'global', group: 'edit' },
  { id: 'undo', combos: ['mod+z'], scope: 'global', group: 'edit' },
  { id: 'redo', combos: ['mod+y', 'mod+shift+z'], scope: 'global', group: 'edit' },
  { id: 'center', combos: ['f'], scope: 'global', group: 'view' },
  { id: 'fit', combos: ['shift+f'], scope: 'global', group: 'view' },
  { id: 'toggleList', combos: ['l'], scope: 'global', group: 'view' },
  { id: 'toggleDetail', combos: ['d'], scope: 'global', group: 'view' },
  { id: 'togglePalette', combos: ['b'], scope: 'global', group: 'view' },
]

const BY_COMBO = new Map<string, Shortcut>(SHORTCUTS.flatMap((s) => s.combos.map((c) => [c, s] as const)))

type KeyLike = Pick<KeyboardEvent, 'key' | 'ctrlKey' | 'metaKey' | 'shiftKey' | 'altKey'>

/** Combo normalizado de un evento de teclado. */
export function eventCombo(e: KeyLike): string {
  const key = e.key.toLowerCase()
  const isSymbol = e.key.length === 1 && !/[a-z0-9]/i.test(e.key)
  const parts: string[] = []
  if (e.ctrlKey || e.metaKey) parts.push('mod')
  if (e.altKey) parts.push('alt')
  if (e.shiftKey && !isSymbol) parts.push('shift')
  parts.push(key)
  return parts.join('+')
}

export function shortcutFor(e: KeyLike): Shortcut | undefined {
  return BY_COMBO.get(eventCombo(e))
}

/** Texto de un combo para la ayuda: `mod+shift+z` → «Ctrl+Mayús+Z». */
export function formatCombo(combo: string, lang: string): string {
  const names: Record<string, [string, string]> = {
    mod: ['Ctrl', 'Ctrl'],
    shift: ['Mayús', 'Shift'],
    alt: ['Alt', 'Alt'],
    escape: ['Esc', 'Esc'],
    enter: ['Intro', 'Enter'],
    delete: ['Supr', 'Del'],
  }
  const i = lang === 'en' ? 1 : 0
  return combo
    .split('+')
    .map((p) => names[p]?.[i] ?? p.toUpperCase())
    .join('+')
}

/** ¿Escribe el usuario en un campo o está en un diálogo? Ahí los atajos no se tocan. */
export function isTypingTarget(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null
  if (!el || !el.tagName) return false
  if (el.isContentEditable) return true
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName)) return true
  return Boolean(el.closest?.('[role="dialog"]'))
}

export const inCanvas = (t: EventTarget | null): boolean => Boolean((t as HTMLElement | null)?.closest?.('[data-graph-canvas]'))
