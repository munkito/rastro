import { X } from 'lucide-react'
import { useEffect, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { clearMark, layout, showAll, useLayoutStore } from './actions'
import { usePanels } from './panels'
import { PathList, PathToggle, usePathSteps } from './PathSteps'
import { useViewStore } from './viewStore'

const AUTO_CLOSE_MS = 6000
const link =
  'min-h-[44px] rounded-sm px-s2 font-medium text-accent underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent pointer-fine:min-h-0'

function Chip({ children, onClose, closeLabel, role }: { children: ReactNode; onClose?: () => void; closeLabel?: string; role?: 'alert' }) {
  return (
    <div role={role} className="flex max-w-full items-center gap-s1 rounded-md border border-line bg-panel py-s1 pl-s3 pr-s1 text-13 text-ink shadow-float">
      {children}
      {onClose && (
        <button
          type="button"
          onClick={onClose}
          aria-label={closeLabel}
          title={closeLabel}
          className="inline-flex min-h-[44px] min-w-[44px] shrink-0 items-center justify-center rounded-sm text-ink-2 hover:bg-panel-2 focus-visible:outline-2 focus-visible:outline-accent pointer-fine:size-8 pointer-fine:min-h-0 pointer-fine:min-w-0"
        >
          <X size={14} strokeWidth={1.75} aria-hidden />
        </button>
      )}
    </div>
  )
}

/**
 * Estado del análisis sobre el lienzo (abajo a la izquierda, como mucho tres avisos):
 * 1. el layout: en marcha con «Parar», recién hecho (con «Reanudar» si es orgánico) o su error;
 * 2. la vista: lo oculto y lo resaltado juntos, con «Mostrar todo» y quitar el resaltado;
 * 3. el resultado de la última acción, que se cierra solo.
 * Solo lo pasajero se anuncia (región `aria-live` aparte); el error, con `role="alert"`.
 */
export function AnalysisStatus() {
  const { t } = useTranslation()
  const hidden = useViewStore((s) => s.hidden.size)
  const marked = useViewStore((s) => s.marked)
  const job = useLayoutStore((s) => s.job)
  const last = useLayoutStore((s) => s.last)
  const error = useLayoutStore((s) => s.error)
  const note = usePanels((s) => s.note)
  const searching = usePanels((s) => s.search)
  const direction = usePanels((s) => s.direction)
  const set = usePanels((s) => s.set)
  const steps = usePathSteps()
  const pathShown = marked?.reason === 'path' && marked.nodes.length > 0

  useEffect(() => {
    if (!note) return
    const h = setTimeout(() => set({ note: null }), AUTO_CLOSE_MS)
    return () => clearTimeout(h)
  }, [note, set])
  useEffect(() => {
    if (!last) return
    const h = setTimeout(() => useLayoutStore.setState({ last: null }), AUTO_CLOSE_MS * 2)
    return () => clearTimeout(h)
  }, [last])

  const noteText =
    note?.code === 'path'
      ? t('analysis.note.path', { count: note.hops })
      : note?.code === 'no_path'
        ? t('analysis.note.no_path')
        : note?.code === 'selected'
          ? t('analysis.note.selected', { count: note.count })
          : note?.code === 'filtered'
            ? t('analysis.note.filtered', { count: note.count })
            : ''
  const running = job ? t('analysis.layout.running', { kind: t(`analysis.layout.${job.kind}`) }) : ''
  const done = !job && last ? t('analysis.layout.done', { count: last.moved }) : ''
  // con la búsqueda abierta, su contador ya dice lo resaltado
  // el resaltado de un paso de machine es pasajero (pasar el ratón por su fila): no sale aquí
  const showMark = marked && marked.reason !== 'step' && !(searching && marked.reason === 'search')
  // el aviso del camino o del filtro ya lo dice el de lo resaltado: no se repite en otro
  const noteChip =
    (note?.code === 'path' && marked?.reason === 'path') || (note?.code === 'filtered' && marked?.reason === 'filter') ? '' : noteText
  return (
    <>
      <p className="sr-only" aria-live="polite">
        {[running, done, noteText].filter(Boolean).join(' ')}
      </p>
      <div
        role="group"
        data-analysis-status
        data-canvas-overlay
        aria-label={t('analysis.status_label')}
        className="pointer-events-none absolute bottom-s4 left-s4 z-20 flex max-w-[calc(100%-2rem)] flex-col items-start gap-s2 md:max-w-[calc(50%-1.5rem)] [&>*]:pointer-events-auto"
      >
        {job ? (
          <Chip>
            <span>{running}</span>
            {job.kind === 'organic' && (
              <>
                <progress max={1} value={job.done} aria-label={t('analysis.layout.progress')} className="h-1 w-24 accent-[var(--accent)]" />
                <button type="button" className={link} onClick={job.stop}>
                  {t('analysis.layout.stop')}
                </button>
              </>
            )}
          </Chip>
        ) : error ? (
          <Chip role="alert" onClose={() => useLayoutStore.setState({ error: null })} closeLabel={t('analysis.close')}>
            <span className="text-err">{t(`analysis.layout.error_${error}`)}</span>
          </Chip>
        ) : last ? (
          <Chip onClose={() => useLayoutStore.setState({ last: null })} closeLabel={t('analysis.close')}>
            <span>{done}</span>
            {last.kind === 'organic' && (
              <button type="button" className={link} onClick={() => void layout('organic', direction)}>
                {t('analysis.layout.resume')}
              </button>
            )}
          </Chip>
        ) : null}
        {(hidden > 0 || showMark) && (
          <Chip onClose={showMark ? clearMark : undefined} closeLabel={t('analysis.view.clear_mark')}>
            {showMark && (
              <span className="flex items-center gap-s1">
                <span className="inline-block size-2 shrink-0 rounded-full bg-warn" aria-hidden />
                {t(`analysis.marked.${marked.reason}`, { count: marked.reason === 'path' ? marked.links.length : marked.nodes.length })}
              </span>
            )}
            {showMark && pathShown && <PathToggle open={steps.open} onToggle={steps.toggle} controls={steps.id} />}
            {showMark && hidden > 0 && <span aria-hidden className="text-ink-2">·</span>}
            {hidden > 0 && (
              <>
                <span>{t('analysis.hidden', { count: hidden })}</span>
                <button type="button" className={link} onClick={showAll}>
                  {t('analysis.view.show_all_short')}
                </button>
              </>
            )}
          </Chip>
        )}
        {showMark && pathShown && steps.open && <PathList id={steps.id} nodes={marked.nodes} />}
        {noteChip && (
          <Chip onClose={() => set({ note: null })} closeLabel={t('analysis.close')}>
            <span>{noteChip}</span>
          </Chip>
        )}
      </div>
    </>
  )
}
