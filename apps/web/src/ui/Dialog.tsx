import { useEffect, useId, useRef } from 'react'
import type { ReactNode, RefObject } from 'react'
import { createPortal } from 'react-dom'
import { cn } from './cn'

interface Props {
  open: boolean
  title: string
  onClose: () => void
  children: ReactNode
  /** Diálogo ancho (asistentes con tablas): hasta 48 rem en vez de 28. */
  wide?: boolean
  /** Dónde empieza el foco (por defecto, el primer elemento enfocable). */
  initialFocus?: RefObject<HTMLElement | null>
}

const FOCUSABLE = 'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'

/** Diálogo modal: foco atrapado, Escape cierra y el foco vuelve al origen. */
export function Dialog({ open, title, onClose, children, wide = false, initialFocus }: Props) {
  const ref = useRef<HTMLDivElement>(null)
  const titleId = useId()
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose
  const focusRef = useRef(initialFocus)
  focusRef.current = initialFocus

  useEffect(() => {
    if (!open) return
    const previous = document.activeElement as HTMLElement | null
    const root = ref.current
    // Fondo inerte y sin desplazamiento mientras el diálogo está abierto.
    const app = document.getElementById('root')
    const prevOverflow = document.body.style.overflow
    app?.setAttribute('inert', '')
    document.body.style.overflow = 'hidden'
    // Si no hay nada enfocable (cuerpo en «cargando»), el foco va al propio diálogo (`tabIndex={-1}`).
    ;(focusRef.current?.current ?? root?.querySelector<HTMLElement>(FOCUSABLE) ?? root)?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onCloseRef.current()
        return
      }
      if (e.key !== 'Tab' || !root) return
      const items = Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => !el.hasAttribute('disabled'))
      const first = items[0]
      const last = items[items.length - 1]
      if (!first || !last) {
        e.preventDefault()
        root.focus()
        return
      }
      if (document.activeElement === root) {
        e.preventDefault()
        ;(e.shiftKey ? last : first).focus()
        return
      }
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault()
        last.focus()
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      app?.removeAttribute('inert')
      document.body.style.overflow = prevOverflow
      previous?.focus()
    }
  }, [open])

  if (!open) return null
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-s4">
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={cn(
          'max-h-full w-full overflow-y-auto outline-none rounded-lg border border-line bg-panel shadow-float',
          wide ? 'max-w-3xl p-s4 sm:p-s6' : 'max-w-md p-s6',
        )}
      >
        <h2 id={titleId} className="mb-s4 text-18 font-semibold">
          {title}
        </h2>
        {children}
      </div>
    </div>,
    document.body,
  )
}
