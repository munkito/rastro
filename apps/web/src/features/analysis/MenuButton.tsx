import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { cn } from '@/ui/cn'

export type MenuEntry =
  | { kind: 'item'; key: string; label: string; onSelect: () => void; disabled?: boolean; hint?: string; keys?: string }
  | { kind: 'group'; key: string; label: string }
  | { kind: 'radio'; key: string; label: string; checked: boolean; onSelect: () => void }

const btn =
  'inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md text-ink hover:bg-panel-2 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-transparent pointer-fine:h-8 pointer-fine:min-h-0 pointer-fine:min-w-8'
const row =
  'flex min-h-[44px] w-full items-center justify-between gap-s3 rounded-sm px-s3 text-left text-14 text-ink outline-none hover:bg-panel-2 focus-visible:bg-panel-2 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent disabled:cursor-not-allowed disabled:text-ink-2 disabled:hover:bg-transparent pointer-fine:min-h-8'

/**
 * Botón de barra que abre un menú (patrón «menu button» de WAI-ARIA): flechas, Inicio y Fin entre
 * opciones, Escape cierra y devuelve el foco al botón, y un clic fuera también cierra.
 */
export function MenuButton({ label, icon, entries, disabled }: { label: string; icon: ReactNode; entries: MenuEntry[]; disabled?: boolean }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const button = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    menu.current?.querySelector<HTMLElement>('[role^="menuitem"]:not([disabled])')?.focus()
    const onDown = (e: PointerEvent) => {
      const t = e.target as Node
      if (!menu.current?.contains(t) && !button.current?.contains(t)) setOpen(false)
    }
    document.addEventListener('pointerdown', onDown)
    return () => document.removeEventListener('pointerdown', onDown)
  }, [open])

  const close = (focus = true) => {
    setOpen(false)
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
    const items = Array.from(menu.current?.querySelectorAll<HTMLElement>('[role^="menuitem"]:not([disabled])') ?? [])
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
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        disabled={disabled}
        onClick={() => setOpen(!open)}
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
          className="absolute left-0 top-full z-40 mt-s1 max-h-[min(36rem,calc(100dvh-8rem))] w-72 max-w-[calc(100vw-1rem)] overflow-y-auto rounded-md border border-line bg-panel p-s1 shadow-float"
        >
          {entries.map((en) =>
            en.kind === 'group' ? (
              <p key={en.key} role="presentation" className="px-s3 pb-s1 pt-s2 text-12 font-semibold uppercase tracking-wide text-ink-2 first:pt-s1">
                {en.label}
              </p>
            ) : (
              <button
                key={en.key}
                type="button"
                role={en.kind === 'radio' ? 'menuitemradio' : 'menuitem'}
                aria-checked={en.kind === 'radio' ? en.checked : undefined}
                disabled={en.kind === 'item' ? en.disabled : undefined}
                aria-keyshortcuts={en.kind === 'item' ? en.keys : undefined}
                onClick={() => {
                  en.onSelect()
                  if (en.kind === 'item') close()
                }}
                className={row}
              >
                <span className="flex min-w-0 items-center gap-s2">
                  {en.kind === 'radio' && <span aria-hidden className={cn('size-2 shrink-0 rounded-full border border-ink-2', en.checked && 'border-accent bg-accent')} />}
                  <span className="truncate">{en.label}</span>
                </span>
                {en.kind === 'item' && en.hint && <kbd aria-hidden className="shrink-0 font-mono text-12 text-ink-2">{en.hint}</kbd>}
              </button>
            ),
          )}
        </div>
      )}
    </div>
  )
}
