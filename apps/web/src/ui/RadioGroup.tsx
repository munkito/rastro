import type { ReactNode } from 'react'
import { cn } from './cn'

export interface RadioOption<V extends string> {
  v: V
  label: ReactNode
  disabled?: boolean
}

/**
 * Grupo de radios con `fieldset` y `legend` (DESIGN_SYSTEM §15f): filas de 44 px, 32 con ratón; `inline` pone las
 * opciones en fila (grupos cortos). `describedBy` apunta al texto que explica una opción desactivada.
 */
export function RadioGroup<V extends string>({
  legend,
  name,
  value,
  options,
  onChange,
  inline = false,
  describedBy,
}: {
  legend: string
  name: string
  value: V
  options: RadioOption<V>[]
  onChange: (v: V) => void
  inline?: boolean
  describedBy?: string
}) {
  return (
    <fieldset className={cn('flex min-w-0 gap-s2', inline ? 'flex-row flex-wrap gap-x-s4' : 'flex-col')} aria-describedby={describedBy}>
      <legend className="mb-s1 text-13 font-medium text-ink-2">{legend}</legend>
      {options.map((o) => (
        <label
          key={o.v}
          className="flex min-h-[44px] cursor-pointer items-start gap-s2 py-[10px] text-14 pointer-fine:min-h-8 pointer-fine:py-[6px] has-[:disabled]:cursor-not-allowed has-[:disabled]:opacity-50"
        >
          <input
            type="radio"
            className="mt-px size-5 shrink-0 accent-[var(--accent)]"
            name={name}
            value={o.v}
            checked={value === o.v}
            disabled={o.disabled}
            onChange={() => onChange(o.v)}
          />
          <span className="min-w-0">{o.label}</span>
        </label>
      ))}
    </fieldset>
  )
}
