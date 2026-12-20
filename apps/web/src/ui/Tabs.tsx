import { useId, useRef } from 'react'
import type { KeyboardEvent, ReactNode } from 'react'
import { cn } from './cn'

export interface TabItem<V extends string> {
  id: V
  label: string
}

interface Props<V extends string> {
  label: string
  tabs: TabItem<V>[]
  value: V
  onChange: (id: V) => void
  /** Contenido de la pestaña activa (va dentro del `tabpanel`). */
  children: ReactNode
}

/** Pestañas (patrón *tabs* de WAI-ARIA con activación automática): flechas, Inicio y Fin; un solo tab stop. */
export function Tabs<V extends string>({ label, tabs, value, onChange, children }: Props<V>) {
  const base = useId()
  const list = useRef<HTMLDivElement>(null)
  const tabId = (id: string) => `${base}-tab-${id}`
  const move = (e: KeyboardEvent, i: number) => {
    const last = tabs.length - 1
    const next = e.key === 'ArrowRight' ? (i === last ? 0 : i + 1) : e.key === 'ArrowLeft' ? (i === 0 ? last : i - 1) : e.key === 'Home' ? 0 : e.key === 'End' ? last : -1
    if (next < 0) return
    e.preventDefault()
    const target = tabs[next]!
    onChange(target.id)
    list.current?.querySelector<HTMLElement>(`[id="${tabId(target.id)}"]`)?.focus()
  }
  return (
    <div>
      <div ref={list} role="tablist" aria-label={label} className="mb-s4 flex gap-s1 overflow-x-auto border-b border-line px-s1 pt-s1">
        {tabs.map((tab, i) => {
          const on = tab.id === value
          return (
            <button
              key={tab.id}
              id={tabId(tab.id)}
              type="button"
              role="tab"
              aria-selected={on}
              aria-controls={`${base}-panel`}
              tabIndex={on ? 0 : -1}
              onClick={() => onChange(tab.id)}
              onKeyDown={(e) => move(e, i)}
              className={cn(
                'min-h-[44px] shrink-0 border-b-2 px-s3 focus-visible:outline-offset-[-2px] text-14 font-medium pointer-fine:min-h-9',
                on ? 'border-accent text-ink' : 'border-transparent text-ink-2 hover:bg-panel-2 hover:text-ink',
              )}
            >
              {tab.label}
            </button>
          )
        })}
      </div>
      <div id={`${base}-panel`} role="tabpanel" aria-labelledby={tabId(value)} tabIndex={0} className="outline-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">
        {children}
      </div>
    </div>
  )
}
