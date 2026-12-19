import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useGraphStore } from '../graph/store'

const link =
  'min-h-[44px] rounded-sm px-s2 font-medium text-accent underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent pointer-fine:min-h-0'

/**
 * Los saltos del camino resaltado, como texto: al encuadrar un grafo ancho no siempre caben todas las
 * etiquetas en el lienzo, y el pasar el ratón no llega con teclado ni en pantallas táctiles (WCAG 1.3.1).
 */
export function PathToggle({ open, onToggle, controls }: { open: boolean; onToggle: () => void; controls: string }) {
  const { t } = useTranslation()
  return (
    <button type="button" className={link} aria-expanded={open} aria-controls={controls} onClick={onToggle}>
      {t(open ? 'analysis.path_steps.hide' : 'analysis.path_steps.show')}
    </button>
  )
}

export function PathList({ id, nodes }: { id: string; nodes: readonly string[] }) {
  const { t } = useTranslation()
  const model = useGraphStore((s) => s.engine?.model)
  return (
    <ol
      id={id}
      aria-label={t('analysis.path_steps.label')}
      className="max-h-48 max-w-full overflow-auto rounded-md border border-line bg-panel px-s3 py-s2 text-13 text-ink shadow-float"
    >
      {nodes.map((n, i) => (
        <li key={n} className="flex gap-s2 py-[2px]">
          <span className="w-5 shrink-0 text-right tabular-nums text-ink-2">{i + 1}.</span>
          <span className="break-all">{model?.entities.get(n)?.value ?? '—'}</span>
        </li>
      ))}
    </ol>
  )
}

export function usePathSteps() {
  const [open, setOpen] = useState(false)
  const id = useId()
  return { open, toggle: () => setOpen((o) => !o), close: () => setOpen(false), id }
}
