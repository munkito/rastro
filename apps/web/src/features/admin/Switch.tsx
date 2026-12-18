import { useId } from 'react'

/** Interruptor accesible (checkbox con role=switch) con su etiqueta. */
export function Switch({ label, checked, onChange, disabled, hideLabel = false }: { label: string; checked: boolean; onChange: (value: boolean) => void; disabled?: boolean; hideLabel?: boolean }) {
  const id = useId()
  return (
    <label htmlFor={id} className="inline-flex min-h-[44px] items-center gap-s2 text-14 pointer-fine:min-h-0">
      <input id={id} type="checkbox" role="switch" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} className="h-4 w-4 accent-[var(--accent)]" />
      <span className={hideLabel ? 'sr-only' : undefined}>{label}</span>
    </label>
  )
}
