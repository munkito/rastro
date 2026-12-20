import { useId } from 'react'
import type {
  InputHTMLAttributes,
  ReactNode,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from 'react'
import { AlertCircle } from 'lucide-react'
import { cn } from './cn'

const control =
  'w-full rounded-sm border bg-panel px-s2 text-14 text-ink placeholder:text-ink-2 ' +
  'disabled:cursor-not-allowed disabled:opacity-50'

interface FieldProps {
  label: string
  error?: string | undefined
  hint?: string | undefined
  required?: boolean
  children: (p: { id: string; describedBy: string | undefined; invalid: boolean }) => ReactNode
}

/** Etiqueta + control + mensaje de error (aria-live) en un solo bloque. */
export function Field({ label, error, hint, required, children }: FieldProps) {
  const id = useId()
  const errId = `${id}-err`
  const hintId = `${id}-hint`
  const describedBy = [error ? errId : null, hint ? hintId : null].filter(Boolean).join(' ')
  return (
    <div className="flex flex-col gap-s1">
      <label htmlFor={id} className="text-13 font-medium text-ink">
        {label}
        {required && (
          <span aria-hidden className="text-err">
            {' *'}
          </span>
        )}
      </label>
      {children({ id, describedBy: describedBy || undefined, invalid: Boolean(error) })}
      {hint && (
        <p id={hintId} className="text-13 text-ink-2">
          {hint}
        </p>
      )}
      <div aria-live="polite" id={errId}>
        {error && (
          <p className="flex items-start gap-s1 text-13 text-err">
            <AlertCircle size={16} strokeWidth={1.75} className="mt-px shrink-0" aria-hidden />
            <span>{error}</span>
          </p>
        )}
      </div>
    </div>
  )
}

type CommonProps = { label: string; error?: string | undefined; hint?: string | undefined }

export function TextInput({
  label,
  error,
  hint,
  className,
  ...rest
}: CommonProps & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <Field label={label} error={error} hint={hint} required={rest.required}>
      {({ id, describedBy, invalid }) => (
        <input
          id={id}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          className={cn(control, 'min-h-[44px] pointer-fine:h-8 pointer-fine:min-h-0', invalid ? 'border-err' : 'border-line-strong', className)}
          {...rest}
        />
      )}
    </Field>
  )
}

export function SelectInput({
  label,
  error,
  hint,
  className,
  children,
  ...rest
}: CommonProps & SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <Field label={label} error={error} hint={hint} required={rest.required}>
      {({ id, describedBy, invalid }) => (
        <select
          id={id}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          className={cn(control, 'min-h-[44px] pointer-fine:h-8 pointer-fine:min-h-0', invalid ? 'border-err' : 'border-line-strong', className)}
          {...rest}
        >
          {children}
        </select>
      )}
    </Field>
  )
}

export function TextArea({
  label,
  error,
  hint,
  className,
  describedByExtra,
  ...rest
}: CommonProps & { describedByExtra?: string } & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <Field label={label} error={error} hint={hint} required={rest.required}>
      {({ id, describedBy, invalid }) => (
        <textarea
          id={id}
          aria-describedby={[describedBy, describedByExtra].filter(Boolean).join(' ') || undefined}
          aria-invalid={invalid || undefined}
          className={cn(control, 'py-s1', invalid ? 'border-err' : 'border-line-strong', className)}
          rows={3}
          {...rest}
        />
      )}
    </Field>
  )
}
