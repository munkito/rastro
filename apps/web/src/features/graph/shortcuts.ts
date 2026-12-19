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
  | 'navigate'
  | 'openDetail'
  | 'nextLink'
  | 'prevLink'
  | 'transforms'
  | 'toggleOutput'
  | 'search'
  | 'filter'
  | 'hide'
  | 'isolate'
  | 'showAll'

/** `canvas`: solo con el foco en el lienzo (Intro sobre un botón no debe editar). */
export type Scope = 'global' | 'canvas'

export interface Shortcut {
  id: ShortcutId
  combos: readonly string[]
  scope: Scope
  /** Clave i18n: `graph.shortcuts.<id>`. */
  group: 'selection' | 'edit' | 'view' | 'analysis' | 'navigate' | 'help'
  /**
   * Atajo de una sola tecla con alcance global (WCAG 2.1.4): se puede desactivar en la ayuda `?`.
   * Los de alcance `canvas` solo actúan con el foco en el lienzo y quedan exentos.
   */
  single?: boolean
}

export const SHORTCUTS: readonly Shortcut[] = [
  { id: 'help', combos: ['?'], scope: 'global', group: 'help' },
  { id: 'selectAll', combos: ['mod+a'], scope: 'global', group: 'selection' },
  { id: 'clear', combos: ['escape'], scope: 'canvas', group: 'selection' },
  { id: 'edit', combos: ['f2'], scope: 'canvas', group: 'edit' },
  { id: 'delete', combos: ['delete'], scope: 'global', group: 'edit' },
  // Ctrl+V lo recoge el evento `paste` del navegador (es el único que puede leer el portapapeles).
  { id: 'paste', combos: ['mod+v'], scope: 'global', group: 'edit' },
  { id: 'pasteDialog', single: true, combos: ['p'], scope: 'global', group: 'edit' },
  { id: 'undo', combos: ['mod+z'], scope: 'global', group: 'edit' },
  { id: 'redo', combos: ['mod+y', 'mod+shift+z'], scope: 'global', group: 'edit' },
  { id: 'center', single: true, combos: ['f'], scope: 'global', group: 'view' },
  { id: 'fit', single: true, combos: ['shift+f'], scope: 'global', group: 'view' },
  { id: 'toggleList', single: true, combos: ['l'], scope: 'global', group: 'view' },
  { id: 'toggleDetail', single: true, combos: ['d'], scope: 'global', group: 'view' },
  { id: 'togglePalette', single: true, combos: ['b'], scope: 'global', group: 'view' },
  { id: 'toggleOutput', single: true, combos: ['o'], scope: 'global', group: 'view' },
  // Análisis (F3a): buscar y filtrar con Ctrl; ocultar, aislar y mostrar todo con una tecla.
  { id: 'search', combos: ['mod+f'], scope: 'global', group: 'analysis' },
  { id: 'filter', combos: ['mod+shift+f'], scope: 'global', group: 'analysis' },
  { id: 'hide', single: true, combos: ['h'], scope: 'global', group: 'analysis' },
  { id: 'isolate', single: true, combos: ['i'], scope: 'global', group: 'analysis' },
  { id: 'showAll', single: true, combos: ['shift+h'], scope: 'global', group: 'analysis' },
  // Teclado en el lienzo: flechas al vecino más cercano, Intro al detalle, [ y ] de enlace en enlace.
  { id: 'navigate', combos: ['arrowup', 'arrowdown', 'arrowleft', 'arrowright'], scope: 'canvas', group: 'navigate' },
  { id: 'openDetail', combos: ['enter'], scope: 'canvas', group: 'navigate' },
  { id: 'nextLink', combos: [']'], scope: 'canvas', group: 'navigate' },
  { id: 'prevLink', combos: ['['], scope: 'canvas', group: 'navigate' },
  { id: 'transforms', combos: ['shift+f10', 'contextmenu'], scope: 'canvas', group: 'navigate' },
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
    arrowup: ['↑', '↑'],
    arrowdown: ['↓', '↓'],
    arrowleft: ['←', '←'],
    arrowright: ['→', '→'],
    contextmenu: ['Tecla de menú', 'Menu key'],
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
