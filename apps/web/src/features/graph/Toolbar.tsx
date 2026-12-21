import {
  CalendarClock,
  ClipboardPaste,
  Ellipsis,
  Workflow,
  Keyboard,
  Link2,
  List,
  ListTree,
  Maximize,
  Pin,
  PinOff,
  Redo2,
  SquareDashedMousePointer,
  Trash2,
  Undo2,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { cn } from '@/ui/cn'
import { countSummary } from './counts'
import { useGraphStore } from './store'
import type { CanvasApi } from './Canvas'
import { AnalysisMenu, LayoutMenu } from '../analysis/AnalysisMenu'
import { FileMenu } from '../importexport/FileMenu'
import { ViewletMenu } from '../viewlets/ViewletMenu'
import { useViewletStore } from '../viewlets/store'
import { selectedEntityIds } from './useGraphShortcuts'

const btn =
  'inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md text-ink hover:bg-panel-2 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-transparent pointer-fine:h-8 pointer-fine:min-h-0 pointer-fine:min-w-8'

function Tool({ label, onClick, disabled, children }: { label: string; onClick: () => void; disabled?: boolean; children: ReactNode }) {
  return (
    <button type="button" aria-label={label} title={label} disabled={disabled} onClick={onClick} className={btn}>
      {children}
    </button>
  )
}

const ic = { size: 16, strokeWidth: 1.75, 'aria-hidden': true } as const

export function Toolbar({
  graphId,
  api,
  list,
  onList,
  onHelp,
  onPaste,
  output = false,
  onOutput,
  onTransforms,
  automation = false,
  onAutomation,
}: {
  graphId: string
  api: () => CanvasApi | null
  list: boolean
  onList: () => void
  output?: boolean
  onOutput?: () => void
  onHelp: () => void
  onPaste: () => void
  /** Abre el menú de transforms de la selección, anclado al botón (para táctil y descubrimiento). */
  onTransforms?: (at: { x: number; y: number }) => void
  /** Panel «Automatización» (triggers y programaciones): abierto y cómo alternarlo. */
  automation?: boolean
  onAutomation?: () => void
}) {
  const { t } = useTranslation()
  const s = useGraphStore()
  const [more, setMore] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const moreRef = useRef<HTMLButtonElement>(null)
  // «Más acciones» (pantallas estrechas) se cierra con un clic fuera, con Escape (el foco vuelve a «…») y al elegir
  // un «Ver por», para no dejar el panel tapando el lienzo
  useEffect(() => {
    if (!more) return
    const outside = (e: PointerEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setMore(false)
    }
    const unsub = useViewletStore.subscribe((s, prev) => {
      if (s.active !== prev.active) setMore(false)
    })
    document.addEventListener('pointerdown', outside)
    return () => {
      document.removeEventListener('pointerdown', outside)
      unsub()
    }
  }, [more])
  const hasSel = s.selection.length > 0
  const pinned = s.engine && s.selection.length > 0 && s.selection.every((id) => s.engine?.model.entities.get(id)?.pinned)
  const w = s.readOnly
  const status =
    s.sync === 'offline'
      ? t('graph.status.offline')
      : s.pending > 0 || s.sync === 'syncing'
        ? t('graph.status.syncing')
        : t('graph.status.saved')
  // Una sola fila: en pantallas estrechas lo secundario va a un menú («Más acciones»). Es el mismo
  // contenido (sin duplicar botones): solo cambia cómo se coloca.
  const run = (f: () => void) => () => {
    f()
    setMore(false)
  }
  return (
    <div
      ref={rootRef}
      role="toolbar"
      aria-label={t('graph.toolbar.label')}
      className="relative flex items-center gap-x-s1 border-b border-line bg-panel px-s2 py-s1"
    >
      <Tool label={t('graph.toolbar.undo')} onClick={s.undo} disabled={w || !s.canUndo}>
        <Undo2 {...ic} />
      </Tool>
      <Tool label={t('graph.toolbar.redo')} onClick={s.redo} disabled={w || !s.canRedo}>
        <Redo2 {...ic} />
      </Tool>
      <button
        type="button"
        aria-label={t('graph.toolbar.select_mode')}
        title={t('graph.toolbar.select_mode')}
        aria-pressed={s.selectMode}
        onClick={() => s.setSelectMode(!s.selectMode)}
        className={cn(btn, s.selectMode && 'bg-accent text-accent-ink hover:bg-accent')}
      >
        <SquareDashedMousePointer {...ic} />
      </button>
      <Tool label={t('graph.toolbar.zoom_fit')} onClick={() => api()?.fit()}>
        <Maximize {...ic} />
      </Tool>
      <AnalysisMenu onFocusSelection={() => api()?.focus(selectedEntityIds())} />
      <LayoutMenu />
      <button
        ref={moreRef}
        type="button"
        aria-label={t('graph.toolbar.more')}
        title={t('graph.toolbar.more')}
        aria-expanded={more}
        aria-controls="toolbar-more"
        onClick={() => setMore(!more)}
        className={cn(btn, 'md:hidden', more && 'bg-panel-2')}
      >
        <Ellipsis {...ic} />
      </button>
      <div
        id="toolbar-more"
        onKeyDown={(e) => {
          // un menú abierto dentro («Ver por») cierra el suyo primero
          if (e.key !== 'Escape' || !more || (e.target as HTMLElement).closest('[role="menu"]')) return
          e.stopPropagation()
          setMore(false)
          moreRef.current?.focus()
        }}
        className={cn(
          'items-center gap-x-s1 md:contents',
          more
            ? 'absolute inset-x-0 top-full z-30 flex flex-wrap border-b border-line bg-panel px-s2 py-s1 shadow-float md:static md:shadow-none'
            : 'max-md:hidden',
        )}
      >
        {/* «Ver por» va aquí: con él fuera, a 375 px la fila no cabe (8 × 44 px + huecos) */}
        <FileMenu graphId={graphId} />
        <ViewletMenu />
        <Tool label={t('graph.toolbar.zoom_in')} onClick={() => api()?.zoomIn()}>
          <ZoomIn {...ic} />
        </Tool>
        <Tool label={t('graph.toolbar.zoom_out')} onClick={() => api()?.zoomOut()}>
          <ZoomOut {...ic} />
        </Tool>
        <span className="mx-s1 h-5 w-px bg-line max-md:hidden" aria-hidden />
        <Tool label={t('graph.toolbar.link')} onClick={run(s.linkSelected)} disabled={w || s.selection.length !== 2}>
          <Link2 {...ic} />
        </Tool>
        <Tool label={pinned ? t('graph.toolbar.unpin') : t('graph.toolbar.pin')} onClick={run(s.togglePin)} disabled={w || !hasSel}>
          {pinned ? <PinOff {...ic} /> : <Pin {...ic} />}
        </Tool>
        <Tool label={t('graph.toolbar.delete')} onClick={run(s.deleteSelection)} disabled={w || !(hasSel || s.linkSel.length)}>
          <Trash2 {...ic} />
        </Tool>
        <span className="mx-s1 h-5 w-px bg-line max-md:hidden" aria-hidden />
        <Tool label={t('graph.toolbar.paste')} onClick={run(onPaste)} disabled={w}>
          <ClipboardPaste {...ic} />
        </Tool>
        <button
          type="button"
          aria-label={t('graph.toolbar.list')}
          title={t('graph.toolbar.list')}
          aria-pressed={list}
          onClick={run(onList)}
          className={cn(btn, list && 'bg-panel-2')}
        >
          <List {...ic} />
        </button>
        {onTransforms && (
          <button
            type="button"
            aria-label={t('transforms.open_menu')}
            title={t('transforms.open_menu')}
            aria-haspopup="dialog"
            disabled={!hasSel}
            onClick={(e) => {
              const r = e.currentTarget.getBoundingClientRect()
              setMore(false)
              onTransforms({ x: r.left, y: r.bottom + 4 })
            }}
            className={btn}
          >
            <Workflow {...ic} />
          </button>
        )}
        {onOutput && (
          <button
            type="button"
            aria-label={t('transforms.open_output')}
            title={t('transforms.open_output')}
            aria-pressed={output}
            onClick={run(onOutput)}
            className={cn(btn, output && 'bg-panel-2')}
          >
            <ListTree {...ic} />
          </button>
        )}
        {onAutomation && (
          <button
            type="button"
            aria-label={t('graph.toolbar.automation')}
            title={t('graph.toolbar.automation')}
            aria-pressed={automation}
            onClick={run(onAutomation)}
            className={cn(btn, automation && 'bg-panel-2')}
          >
            <CalendarClock {...ic} />
          </button>
        )}
        <Tool label={t('graph.toolbar.help')} onClick={run(onHelp)}>
          <Keyboard {...ic} />
        </Tool>
      </div>
      <p
        role="status"
        className={cn('ml-auto flex min-w-0 items-center gap-s3 px-s2 text-13', s.sync === 'offline' ? 'text-warn' : 'text-ink-2')}
      >
        {(hasSel || s.linkSel.length > 0) && (
          <span className="hidden md:inline">
            {t('graph.status.selected', { summary: countSummary(t, s.selection.length, s.linkSel.length) })}
          </span>
        )}
        <span className="hidden md:inline">{countSummary(t, s.entityCount, s.linkCount)}</span>
        <span className="truncate">{status}</span>
      </p>
    </div>
  )
}
