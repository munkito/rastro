import { useEffect, useRef } from 'react'
import type { RefObject } from 'react'
import type { CanvasApi } from './Canvas'
import { inCanvas, isTypingTarget, shortcutFor } from './shortcuts'
import type { ShortcutId } from './shortcuts'
import { useGraphStore } from './store'

export interface PageActions {
  api: () => CanvasApi | null
  toggleList(): void
  toggleDetail(): void
  togglePalette(): void
  openHelp(): void
  openPaste(): void
}

/** Entidades a las que apunta la selección: las marcadas y los extremos de los enlaces marcados. */
export function selectedEntityIds(): string[] {
  const { selection, linkSel, engine } = useGraphStore.getState()
  const ids = new Set(selection)
  for (const id of linkSel) {
    const l = engine?.model.links.get(id)
    if (l) [l.source_id, l.target_id].forEach((x) => ids.add(x))
  }
  return [...ids]
}

/**
 * Manejadores de atajos de la página. `paste` no tiene acción de teclado: lo atiende el evento
 * `paste` del navegador. Un atajo no actúa si se escribe en un campo o hay un diálogo abierto.
 */
export function buildActions(a: PageActions): Partial<Record<ShortcutId, () => void>> {
  const st = () => useGraphStore.getState()
  return {
    help: a.openHelp,
    selectAll: () => st().selectAll(),
    clear: () => st().select([]),
    edit: () => st().selection.length === 1 && st().startEdit(st().selection[0]!),
    delete: () => st().deleteSelection(),
    pasteDialog: a.openPaste,
    undo: () => st().undo(),
    redo: () => st().redo(),
    center: () => {
      const ids = selectedEntityIds()
      if (ids.length) a.api()?.focus(ids)
    },
    fit: () => a.api()?.fit(),
    toggleList: a.toggleList,
    toggleDetail: a.toggleDetail,
    togglePalette: a.togglePalette,
  }
}

/** Escucha el teclado y el pegado dentro de `root` (o con el foco en el cuerpo de la página). */
export function useGraphShortcuts(root: RefObject<HTMLElement | null>, actions: PageActions): void {
  const ref = useRef(actions)
  ref.current = actions
  useEffect(() => {
    const mine = (t: EventTarget | null) => t === document.body || Boolean(root.current?.contains(t as Node))
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || !mine(e.target) || isTypingTarget(e.target)) return
      const sc = shortcutFor(e)
      if (!sc || (sc.scope === 'canvas' && !inCanvas(e.target))) return
      const run = buildActions(ref.current)[sc.id]
      if (!run) return
      run()
      e.preventDefault()
    }
    const onPaste = (e: ClipboardEvent) => {
      if (!mine(e.target) || isTypingTarget(e.target)) return
      const text = e.clipboardData?.getData('text/plain') ?? ''
      if (!text.trim()) return
      e.preventDefault()
      useGraphStore.getState().pasteText(text, ref.current.api()?.center() ?? { x: 0, y: 0 })
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('paste', onPaste)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('paste', onPaste)
    }
  }, [root])
}
