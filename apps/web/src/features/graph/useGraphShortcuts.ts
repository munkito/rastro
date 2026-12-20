import { useEffect, useRef } from 'react'
import type { RefObject } from 'react'
import type { CanvasApi } from './Canvas'
import { cycleLink, DIR_OF_KEY } from './navigate'
import { singleKeyEnabled } from './shortcutSettings'
import { eventCombo, inCanvas, isTypingTarget, shortcutFor } from './shortcuts'
import type { ShortcutId } from './shortcuts'
import { useGraphStore } from './store'
import { hideSelection, isolateSelection, showAll } from '../analysis/actions'
import { usePanels } from '../analysis/panels'

export interface PageActions {
  api: () => CanvasApi | null
  toggleList(): void
  toggleDetail(): void
  togglePalette(): void
  openHelp(): void
  openPaste(): void
  /** Abre el panel de detalle y le da el foco. */
  openDetail?(): void
  /** Abre el menú de transforms de estas entidades en ese punto de la pantalla. */
  openTransforms?(ids: string[], at: { x: number; y: number }): void
  toggleOutput?(): void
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
export function buildActions(a: PageActions): Partial<Record<ShortcutId, (e: Pick<KeyboardEvent, 'key'>) => void>> {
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
    navigate: (e) => {
      const api = a.api()
      const dir = DIR_OF_KEY[eventCombo({ key: e.key, ctrlKey: false, metaKey: false, shiftKey: false, altKey: false })]
      if (!api?.neighbor || !dir) return
      const { anchor, selection } = st()
      const id = api.neighbor(anchor ?? selection[selection.length - 1] ?? null, dir)
      if (!id) return
      st().select([id])
      api.reveal?.(id)
    },
    openDetail: () => {
      if (st().anchor || st().selection.length || st().linkSel.length) a.openDetail?.()
    },
    transforms: () => {
      const ids = selectedEntityIds()
      const { anchor } = st()
      const target = ids.length ? ids : anchor ? [anchor] : []
      const at = target.length ? a.api()?.clientOf?.(anchor && target.includes(anchor) ? anchor : target[0]!) : null
      if (at) a.openTransforms?.(target, at)
    },
    toggleOutput: () => a.toggleOutput?.(),
    search: () => usePanels.getState().set({ search: true }),
    filter: () => usePanels.getState().set({ filter: true }),
    hide: () => st().selection.length && hideSelection(),
    isolate: () => st().selection.length && isolateSelection(),
    showAll,
    nextLink: () => void cycleLink(1),
    prevLink: () => void cycleLink(-1),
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
      // WCAG 2.1.4: los atajos de una sola tecla se pueden desactivar (ajuste en la ayuda `?`)
      if (sc.single && !singleKeyEnabled()) return
      const run = buildActions(ref.current)[sc.id]
      if (!run) return
      run(e)
      e.preventDefault()
    }
    const onPaste = (e: ClipboardEvent) => {
      if (!mine(e.target) || isTypingTarget(e.target)) return
      const text = e.clipboardData?.getData('text/plain') ?? ''
      if (!text.trim()) return
      e.preventDefault()
      // un fallo del análisis no debe quedar sin recoger: no se crea nada
      void useGraphStore.getState().pasteText(text, ref.current.api()?.center() ?? { x: 0, y: 0 }).catch(() => undefined)
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('paste', onPaste)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('paste', onPaste)
    }
  }, [root])
}
