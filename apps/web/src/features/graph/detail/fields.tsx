import { useId, useState } from 'react'
import type { ReactNode } from 'react'
import { AlertCircle } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { cn } from '@/ui/cn'
import type { Parsed } from './validate'
import { useDraft } from './useDraft'

export const inputCls =
  'w-full rounded-sm border bg-panel px-s2 text-14 text-ink disabled:cursor-not-allowed disabled:opacity-50 min-h-[44px] pointer-fine:h-8 pointer-fine:min-h-0'

export function Section({ title, children, id }: { title: string; children: ReactNode; id?: string }) {
  const auto = useId()
  const hid = id ?? auto
  return (
    <section aria-labelledby={hid} className="grid gap-s2 border-t border-line pt-s3">
      <h3 id={hid} className="text-13 font-semibold text-ink-2">
        {title}
      </h3>
      {children}
    </section>
  )
}

export function ErrorLine({ error }: { error: string | null }) {
  return (
    <div aria-live="polite">
      {error && (
        <p className="flex items-start gap-s1 text-13 text-err">
          <AlertCircle size={16} strokeWidth={1.75} className="mt-px shrink-0" aria-hidden />
          <span>{error}</span>
        </p>
      )}
    </div>
  )
}

/**
 * Campo de texto que guarda al salir o con Intro (Escape lo deja como estaba). Si el texto no pasa
 * `parse`, no se envía nada, se queda el borrador y se explica el motivo debajo del campo.
 */
export function CommitField({
  label,
  value,
  parse,
  onCommit,
  mono = false,
  disabled = false,
  rows,
}: {
  label: string
  value: string
  parse: (raw: string) => Parsed
  onCommit: (v: unknown) => void
  mono?: boolean
  disabled?: boolean
  rows?: number
}) {
  const { t } = useTranslation()
  const id = useId()
  const [draft, setDraft] = useDraft(value)
  const [error, setError] = useState<string | null>(null)
  const commit = () => {
    if (draft === value) return setError(null)
    const r = parse(draft)
    if (!r.ok) return setError(t(`graph.validation.${r.error}`))
    setError(null)
    onCommit(r.value)
  }
  const common = {
    id,
    value: draft,
    disabled,
    'aria-invalid': error ? true : undefined,
    'aria-describedby': error ? `${id}-err` : undefined,
    onChange: (e: { target: { value: string } }) => {
      setDraft(e.target.value)
      if (error) setError(null)
    },
    onBlur: commit,
    onKeyDown: (e: React.KeyboardEvent) => {
      e.stopPropagation()
      if (e.key === 'Escape') {
        setDraft(value)
        setError(null)
      } else if (e.key === 'Enter' && !rows) commit()
    },
    className: cn(inputCls, error ? 'border-err' : 'border-line-strong', mono && 'font-mono', rows ? 'py-s1' : ''),
  }
  return (
    <div className="grid gap-s1">
      <label htmlFor={id} className="text-13 font-medium">
        {label}
      </label>
      {rows ? <textarea rows={rows} {...common} /> : <input type="text" {...common} />}
      <div id={`${id}-err`}>
        <ErrorLine error={error} />
      </div>
    </div>
  )
}

export function SelectField<T extends string>({
  label,
  value,
  options,
  onChange,
  disabled,
}: {
  label: string
  value: T
  options: { value: T; label: string }[]
  onChange: (v: T) => void
  disabled?: boolean
}) {
  const id = useId()
  return (
    <div className="grid gap-s1">
      <label htmlFor={id} className="text-13 font-medium">
        {label}
      </label>
      <select
        id={id}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value as T)}
        onKeyDown={(e) => e.stopPropagation()}
        className={cn(inputCls, 'border-line-strong')}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  )
}
