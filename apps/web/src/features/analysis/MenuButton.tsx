import { Check } from 'lucide-react'
import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from 'react'
import { cn } from '@/ui/cn'

export interface MenuItem {
  kind: 'item'
  key: string
  label: string
  onSelect: () => void
  disabled?: boolean
  /** Por qué está desactivada («Selecciona 2 entidades»): se ve bajo la opción y se anuncia. */
  reason?: string
  hint?: string
  keys?: string
}
export interface MenuRadio {
  kind: 'radio'
  key: string
  label: string
  checked: boolean
  onSelect: () => void
}
export interface MenuGroup {
  key: string
  label: string
  /** Línea de ayuda bajo el título del grupo. */
  hint?: string
  items: (MenuItem | MenuRadio)[]
}

const btn =
  'inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md text-ink hover:bg-panel-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-transparent pointer-fine:h-8 pointer-fine:min-h-0 pointer-fine:min-w-8'
const row =
  'flex min-h-[44px] w-full items-center justify-between gap-s3 rounded-sm px-s3 py-s1 text-left text-14 text-ink outline-none hover:bg-panel-2 focus-visible:bg-panel-2 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent aria-disabled:cursor-not-allowed aria-disabled:text-ink-2 aria-disabled:hover:bg-transparent pointer-fine:min-h-8'
const WIDTH = 304
const ITEMS = '[role="menuitem"],[role="menuitemradio"]'

/**
 * Botón de barra que abre un menú (patrón «menu button» de WAI-ARIA). Flechas, Inicio y Fin entre
 * opciones; las flechas también lo abren. Escape cierra y devuelve el foco, y un clic fuera cierra.
 * Las opciones no disponibles se pueden enfocar y dicen por qué (aria-disabled), y el menú se
 * coloca dentro de la ventana aunque el botón esté cerca del borde.
 */
export function MenuButton({ label, icon, groups, disabled }: { label: string; icon: ReactNode; groups: MenuGroup[]; disabled?: boolean }) {
  const [open, setOpen] = useState<null | 'first' | 'last'>(null)
  const [style, setStyle] = useState<CSSProperties>({})
  const id = useId()
  const button = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    if (!open || !button.current) return
    const r = button.current.getBoundingClientRect()
    const width = Math.min(WIDTH, window.innerWidth - 16)
    const left = Math.max(8, Math.min(r.left, window.innerWidth - width - 8))
    const top = r.bottom + 4
    setStyle({ left, top, width, maxHeight: `calc(100dvh - ${Math.round(top) + 8}px)` })
  }, [open])
  useEffect(() => {
    if (!open) return
    const items = menu.current?.querySelectorAll<HTMLElement>(ITEMS)
    items?.[open === 'last' ? items.length - 1 : 0]?.focus()
    const onDown = (e: PointerEvent) => {
      const t = e.target as Node
      if (!menu.current?.contains(t) && !button.current?.contains(t)) setOpen(null)
    }
    document.addEventListener('pointerdown', onDown)
    return () => document.removeEventListener('pointerdown', onDown)
  }, [open])

  const close = (focus = true) => {
    setOpen(null)
    if (focus) button.current?.focus()
  }
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Escape' || e.key === 'Tab') {
      if (e.key === 'Escape') e.preventDefault()
      close(e.key === 'Escape')
      return
    }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return
    e.preventDefault()
    const items = Array.from(menu.current?.querySelectorAll<HTMLElement>(ITEMS) ?? [])
    if (!items.length) return
    const i = items.indexOf(document.activeElement as HTMLElement)
    const n = e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1 : e.key === 'ArrowDown' ? (i + 1) % items.length : (i - 1 + items.length) % items.length
    items[n]!.focus()
  }

  return (
    <div className="relative">
      <button
        ref={button}
        type="button"
        aria-label={label}
        title={label}
        aria-haspopup="menu"
        aria-expanded={Boolean(open)}
        aria-controls={open ? id : undefined}
        disabled={disabled}
        onClick={() => setOpen(open ? null : 'first')}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault()
            setOpen(e.key === 'ArrowUp' ? 'last' : 'first')
          }
        }}
        className={cn(btn, open && 'bg-panel-2')}
      >
        {icon}
      </button>
      {open && (
        <div
          ref={menu}
          id={id}
          role="menu"
          aria-label={label}
          onKeyDown={onKeyDown}
          style={style}
          className="fixed z-40 overflow-y-auto overscroll-contain rounded-md border border-line bg-panel p-s1 shadow-float"
        >
          {groups.map((g) => (
            <div key={g.key} role="group" aria-labelledby={`${id}-${g.key}`} className="border-line [&+&]:mt-s1 [&+&]:border-t [&+&]:pt-s1">
              <p id={`${id}-${g.key}`} className="px-s3 pb-s1 pt-s1 text-13 font-semibold text-ink-2">
                {g.label}
              </p>
              {g.hint && <p className="-mt-s1 px-s3 pb-s1 text-12 text-ink-2">{g.hint}</p>}
              {g.items.map((en) => {
                const off = en.kind === 'item' && en.disabled
                const why = off && en.reason ? `${id}-${en.key}-why` : undefined
                return (
                  <button
                    key={en.key}
                    type="button"
                    role={en.kind === 'radio' ? 'menuitemradio' : 'menuitem'}
                    aria-checked={en.kind === 'radio' ? en.checked : undefined}
                    aria-label={en.label}
                    aria-disabled={off || undefined}
                    aria-describedby={why}
                    aria-keyshortcuts={en.kind === 'item' ? en.keys : undefined}
                    tabIndex={-1}
                    onClick={() => {
                      if (off) return
                      en.onSelect()
                      if (en.kind === 'item') close()
                    }}
                    className={row}
                  >
                    <span className="flex min-w-0 items-start gap-s2">
                      {en.kind === 'radio' && (
                        <Check size={16} strokeWidth={2} aria-hidden className={cn('mt-px shrink-0 text-accent', !en.checked && 'invisible')} />
                      )}
                      <span className="min-w-0">
                        <span className="block">{en.label}</span>
                        {why && (
                          <span id={why} className="block text-12 text-ink-2">
                            {(en as MenuItem).reason}
                          </span>
                        )}
                      </span>
                    </span>
                    {en.kind === 'item' && en.hint && (
                      <kbd aria-hidden className="shrink-0 font-mono text-12 text-ink-2">
                        {en.hint}
                      </kbd>
                    )}
                  </button>
                )
              })}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
