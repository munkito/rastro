import { ChevronDown, ChevronUp, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useGraphStore } from '../graph/store'
import { clearMark, search } from './actions'
import { usePanels } from './panels'

const ic = { size: 16, strokeWidth: 1.75, 'aria-hidden': true } as const
const btn =
  'inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md text-ink hover:bg-panel-2 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-transparent pointer-fine:size-8 pointer-fine:min-h-0 pointer-fine:min-w-0'

/**
 * Búsqueda dentro del grafo (F3a-06): marca las coincidencias, las cuenta y salta de una a otra
 * (Intro, Mayús+Intro o las flechas). Escape cierra y quita la marca.
 */
export function SearchBar({ go }: { go: (id: string) => void }) {
  const { t } = useTranslation()
  const open = usePanels((s) => s.search)
  const set = usePanels((s) => s.set)
  const graph = useGraphStore((s) => s.graph)
  const [q, setQ] = useState('')
  /** Coincidencias y la búsqueda de la que salen (para no saltar a las de una búsqueda anterior). */
  const [found, setFound] = useState<{ q: string; ids: string[] }>({ q: '', ids: [] })
  const hits = found.ids
  const [at, setAt] = useState(-1)
  const input = useRef<HTMLInputElement>(null)

  /** Dónde estaba el foco al abrir: se le devuelve al cerrar (WCAG 2.4.3). */
  const back = useRef<HTMLElement | null>(null)
  useEffect(() => {
    if (!open) return
    back.current = document.activeElement instanceof HTMLElement && document.activeElement !== document.body ? document.activeElement : null
    input.current?.select()
  }, [open])
  // lo que cambia en el grafo (o lo oculto) rehace la búsqueda; con una pausa al teclear
  useEffect(() => {
    if (!open) return
    const h = setTimeout(() => {
      setFound({ q, ids: search(q) })
      setAt(-1)
    }, 150)
    return () => clearTimeout(h)
  }, [q, open, graph])

  if (!open) return null
  const step = (d: 1 | -1) => {
    // Intro antes de que pase la pausa: se busca ya, con el texto que hay
    let ids = hits
    let cur = at
    if (found.q !== q) {
      ids = search(q)
      cur = -1
      setFound({ q, ids })
    }
    if (!ids.length) return
    const n = cur < 0 ? (d === 1 ? 0 : ids.length - 1) : (cur + d + ids.length) % ids.length
    setAt(n)
    useGraphStore.getState().select([ids[n]!])
    go(ids[n]!)
  }
  const close = () => {
    clearMark()
    setQ('')
    setFound({ q: '', ids: [] })
    set({ search: false })
    const to = back.current?.isConnected ? back.current : document.querySelector<HTMLElement>('[data-graph-canvas]')
    to?.focus()
  }
  const count = !q.trim() ? '' : !hits.length ? t('analysis.search.none') : at < 0 ? t('analysis.search.count_total', { count: hits.length }) : t('analysis.search.count', { at: at + 1, count: hits.length })
  return (
    <div role="search" aria-label={t('analysis.search.label')} className="absolute right-s2 top-s2 z-20 flex max-w-[calc(100%-1rem)] items-center gap-s1 rounded-md border border-line bg-panel p-s1 shadow-float">
      <input
        ref={input}
        type="search"
        value={q}
        aria-label={t('analysis.search.label')}
        placeholder={t('analysis.search.placeholder')}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') {
            e.preventDefault()
            step(e.shiftKey ? -1 : 1)
          } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault()
            step(e.key === 'ArrowDown' ? 1 : -1)
          } else if (e.key === 'Escape') {
            e.preventDefault()
            close()
          }
        }}
        className="min-h-[44px] w-56 min-w-0 flex-1 rounded-sm border [&::-webkit-search-cancel-button]:appearance-none border-line-strong bg-bg px-s2 text-14 text-ink placeholder:text-ink-2 pointer-fine:h-8 pointer-fine:min-h-0"
      />
      <span role="status" aria-live="polite" className="min-w-[4.5rem] whitespace-nowrap px-s1 text-13 tabular-nums text-ink-2">
        {count}
      </span>
      <button type="button" className={btn} aria-label={t('analysis.search.prev')} title={t('analysis.search.prev')} disabled={!hits.length} onClick={() => step(-1)}>
        <ChevronUp {...ic} />
      </button>
      <button type="button" className={btn} aria-label={t('analysis.search.next')} title={t('analysis.search.next')} disabled={!hits.length} onClick={() => step(1)}>
        <ChevronDown {...ic} />
      </button>
      <button type="button" className={btn} aria-label={t('analysis.search.close')} title={t('analysis.search.close')} onClick={close}>
        <X {...ic} />
      </button>
    </div>
  )
}
