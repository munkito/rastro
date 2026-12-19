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
  const [hits, setHits] = useState<string[]>([])
  const [at, setAt] = useState(-1)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (open) input.current?.select()
  }, [open])
  // lo que cambia en el grafo (o lo oculto) rehace la búsqueda; con una pausa al teclear
  useEffect(() => {
    if (!open) return
    const h = setTimeout(() => {
      const ids = search(q)
      setHits(ids)
      setAt(-1)
    }, 150)
    return () => clearTimeout(h)
  }, [q, open, graph])

  if (!open) return null
  const step = (d: 1 | -1) => {
    if (!hits.length) return
    const n = at < 0 ? (d === 1 ? 0 : hits.length - 1) : (at + d + hits.length) % hits.length
    setAt(n)
    useGraphStore.getState().select([hits[n]!])
    go(hits[n]!)
  }
  const close = () => {
    clearMark()
    setQ('')
    set({ search: false })
  }
  const count = !q.trim() ? '' : hits.length ? t('analysis.search.count', { at: at + 1 || '–', count: hits.length }) : t('analysis.search.none')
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
        className="min-h-[44px] w-56 min-w-0 rounded-sm border border-line-strong bg-bg px-s2 text-14 text-ink placeholder:text-ink-2 pointer-fine:h-8 pointer-fine:min-h-0"
      />
      <span role="status" aria-live="polite" className="min-w-[5.5rem] whitespace-nowrap px-s1 text-13 tabular-nums text-ink-2">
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
