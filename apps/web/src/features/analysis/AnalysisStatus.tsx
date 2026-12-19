import { X } from 'lucide-react'
import { useEffect, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { clearMark, layout, showAll, useLayoutStore } from './actions'
import { usePanels } from './panels'
import { useViewStore } from './viewStore'

const AUTO_CLOSE_MS = 6000
const link = 'min-h-[44px] rounded-sm px-s2 font-medium text-accent underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-accent pointer-fine:min-h-0'

function Chip({ children, onClose, closeLabel }: { children: ReactNode; onClose?: () => void; closeLabel?: string }) {
  return (
    <div className="flex items-center gap-s1 rounded-md border border-line bg-panel py-s1 pl-s3 pr-s1 text-13 text-ink shadow-float">
      {children}
      {onClose && (
        <button type="button" onClick={onClose} aria-label={closeLabel} title={closeLabel} className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-sm text-ink-2 hover:bg-panel-2 pointer-fine:size-6 pointer-fine:min-h-0 pointer-fine:min-w-0">
          <X size={14} strokeWidth={1.75} aria-hidden />
        </button>
      )}
    </div>
  )
}

/**
 * Estado del análisis sobre el lienzo (abajo a la izquierda): lo oculto, lo marcado, el layout en
 * marcha con «Parar» y «Reanudar», y el resultado de la última acción.
 */
export function AnalysisStatus() {
  const { t } = useTranslation()
  const hidden = useViewStore((s) => s.hidden.size)
  const marked = useViewStore((s) => s.marked)
  const job = useLayoutStore((s) => s.job)
  const last = useLayoutStore((s) => s.last)
  const error = useLayoutStore((s) => s.error)
  const note = usePanels((s) => s.note)
  const direction = usePanels((s) => s.direction)
  const set = usePanels((s) => s.set)

  useEffect(() => {
    if (!note) return
    const h = setTimeout(() => set({ note: null }), AUTO_CLOSE_MS)
    return () => clearTimeout(h)
  }, [note, set])

  const noteText =
    note?.code === 'path'
      ? t('analysis.note.path', { count: note.hops })
      : note?.code === 'no_path'
        ? t('analysis.note.no_path')
        : note?.code === 'selected'
          ? t('analysis.note.selected', { count: note.count })
          : note?.code === 'filtered'
            ? t('analysis.note.filtered', { count: note.count })
            : null
  return (
    <div role="status" aria-live="polite" className="pointer-events-none absolute bottom-s4 left-s4 z-20 flex max-w-[calc(100%-2rem)] flex-col items-start gap-s2 [&>*]:pointer-events-auto">
      {job && (
        <Chip>
          <span>{t('analysis.layout.running', { kind: t(`analysis.layout.${job.kind}`) })}</span>
          {job.kind === 'organic' && (
            <>
              <progress max={1} value={job.done} aria-label={t('analysis.layout.progress')} className="h-1 w-24 accent-[var(--accent)]" />
              <button type="button" className={link} onClick={job.stop}>
                {t('analysis.layout.stop')}
              </button>
            </>
          )}
        </Chip>
      )}
      {!job && last && (
        <Chip onClose={() => useLayoutStore.setState({ last: null })} closeLabel={t('analysis.close')}>
          <span>{t('analysis.layout.done', { count: last.moved })}</span>
          {last.kind === 'organic' && (
            <button type="button" className={link} onClick={() => void layout('organic', direction)}>
              {t('analysis.layout.resume')}
            </button>
          )}
        </Chip>
      )}
      {error && (
        <Chip onClose={() => useLayoutStore.setState({ error: null })} closeLabel={t('analysis.close')}>
          <span className="text-err">{t(`analysis.layout.error_${error}`)}</span>
        </Chip>
      )}
      {hidden > 0 && (
        <Chip>
          <span>{t('analysis.hidden', { count: hidden })}</span>
          <button type="button" className={link} onClick={showAll}>
            {t('analysis.view.show_all_short')}
          </button>
        </Chip>
      )}
      {marked && (
        <Chip onClose={clearMark} closeLabel={t('analysis.view.clear_mark')}>
          <span className="inline-block size-2 rounded-full bg-warn" aria-hidden />
          <span>{t(`analysis.marked.${marked.reason}`, { count: marked.nodes.length })}</span>
        </Chip>
      )}
      {noteText && (
        <Chip onClose={() => set({ note: null })} closeLabel={t('analysis.close')}>
          <span>{noteText}</span>
        </Chip>
      )}
    </div>
  )
}
