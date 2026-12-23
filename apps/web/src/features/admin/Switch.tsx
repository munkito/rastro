import { useId } from 'react'
import { useTranslation } from 'react-i18next'

interface Props {
  label: string
  checked: boolean
  onChange: (value: boolean) => void
  /** Bloqueo sin perder el foco: `aria-disabled` + `aria-busy`, el cambio se ignora. */
  busy?: boolean
  /** Sin permiso para cambiarlo (modo lectura): el campo sigue visible, pero no se puede activar. */
  disabled?: boolean
  /** Textos de `showState` si no valen «Habilitado»/«Deshabilitado» (p. ej. «Activo»/«Inactivo»). */
  stateText?: { on: string; off: string }
  hideLabel?: boolean
  /** Muestra el texto «Activo»/«Inactivo» junto al interruptor (nunca solo color). */
  showState?: boolean
  /** Id del texto que explica el interruptor (ayuda o motivo de que esté desactivado). */
  describedBy?: string
}

/** Interruptor accesible (checkbox con role=switch): pista y pulgar con tokens, área pulsable ≥ 44 px. */
export function Switch({ label, checked, onChange, busy = false, hideLabel = false, showState = false, disabled = false, stateText, describedBy }: Props) {
  const { t } = useTranslation()
  const id = useId()
  return (
    <span className="inline-flex shrink-0 items-center gap-s2">
      <label htmlFor={id} className={`inline-flex min-h-[44px] min-w-[44px] ${disabled ? 'cursor-not-allowed opacity-60' : 'cursor-pointer'} items-center gap-s2 text-14`}>
        <input
          id={id}
          type="checkbox"
          role="switch"
          checked={checked}
          disabled={disabled}
          aria-describedby={describedBy}
          aria-disabled={busy || undefined}
          aria-busy={busy || undefined}
          onChange={(e) => {
            if (!busy) onChange(e.target.checked)
          }}
          className="peer sr-only"
        />
        <span
          aria-hidden
          className={`relative inline-block h-6 w-11 shrink-0 rounded-full transition-colors peer-focus-visible:outline peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-accent motion-reduce:transition-none ${checked ? 'bg-accent' : 'bg-line-strong'} ${busy ? 'opacity-50' : ''}`}
        >
          <span className={`absolute left-0.5 top-0.5 h-5 w-5 rounded-full bg-panel shadow transition-transform motion-reduce:transition-none ${checked ? 'translate-x-5' : ''}`} />
        </span>
        <span className={hideLabel ? 'sr-only' : undefined}>{label}</span>
      </label>
      {showState && (
        <span aria-hidden className="min-w-[7rem] text-13 text-ink-2">
          {checked ? (stateText?.on ?? t('admin.transforms.state_on')) : (stateText?.off ?? t('admin.transforms.state_off'))}
        </span>
      )}
    </span>
  )
}
