import { Link2, Maximize, Pin, PinOff, Redo2, Trash2, Undo2, ZoomIn, ZoomOut } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { cn } from '@/ui/cn'
import { useGraphStore } from './store'
import type { CanvasApi } from './Canvas'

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

export function Toolbar({ api }: { api: () => CanvasApi | null }) {
  const { t } = useTranslation()
  const s = useGraphStore()
  const hasSel = s.selection.length > 0
  const pinned = s.engine && s.selection.length > 0 && s.selection.every((id) => s.engine?.model.entities.get(id)?.pinned)
  const w = s.readOnly
  const status =
    s.sync === 'offline'
      ? t('graph.status.offline')
      : s.pending > 0 || s.sync === 'syncing'
        ? t('graph.status.syncing')
        : t('graph.status.saved')
  return (
    <div role="toolbar" aria-label={t('graph.toolbar.label')} className="flex flex-wrap items-center gap-x-s1 border-b border-line bg-panel px-s2 py-s1">
      <Tool label={t('graph.toolbar.undo')} onClick={s.undo} disabled={w || !s.canUndo}>
        <Undo2 {...ic} />
      </Tool>
      <Tool label={t('graph.toolbar.redo')} onClick={s.redo} disabled={w || !s.canRedo}>
        <Redo2 {...ic} />
      </Tool>
      <span className="mx-s1 h-5 w-px bg-line" aria-hidden />
      <Tool label={t('graph.toolbar.zoom_in')} onClick={() => api()?.zoomIn()}>
        <ZoomIn {...ic} />
      </Tool>
      <Tool label={t('graph.toolbar.zoom_out')} onClick={() => api()?.zoomOut()}>
        <ZoomOut {...ic} />
      </Tool>
      <Tool label={t('graph.toolbar.zoom_fit')} onClick={() => api()?.fit()}>
        <Maximize {...ic} />
      </Tool>
      <span className="mx-s1 h-5 w-px bg-line" aria-hidden />
      <Tool label={t('graph.toolbar.link')} onClick={s.linkSelected} disabled={w || s.selection.length !== 2}>
        <Link2 {...ic} />
      </Tool>
      <Tool label={pinned ? t('graph.toolbar.unpin') : t('graph.toolbar.pin')} onClick={s.togglePin} disabled={w || !hasSel}>
        {pinned ? <PinOff {...ic} /> : <Pin {...ic} />}
      </Tool>
      <Tool label={t('graph.toolbar.delete')} onClick={s.deleteSelection} disabled={w || !hasSel}>
        <Trash2 {...ic} />
      </Tool>
      <p
        role="status"
        className={cn('ml-auto flex items-center gap-s3 px-s2 text-13', s.sync === 'offline' ? 'text-warn' : 'text-ink-2')}
      >
        {hasSel && <span>{t('graph.status.selected', { count: s.selection.length })}</span>}
        <span>{t('graph.status.stats', { entities: s.entityCount, links: s.linkCount })}</span>
        <span>{status}</span>
      </p>
    </div>
  )
}
