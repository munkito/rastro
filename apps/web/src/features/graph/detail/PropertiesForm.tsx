import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import type { EntityProperty } from '@/lib/catalog.generated'
import { CommitField } from './fields'
import { parseProp, propText } from './validate'

/**
 * Propiedades del tipo (catálogo) con su validación. La propiedad que da el valor de la entidad no
 * está aquí: se edita en el campo «Valor». Vacío y no obligatorio quita la propiedad.
 */
export function PropertiesForm({
  props,
  values,
  disabled,
  onChange,
}: {
  props: EntityProperty[]
  values: Record<string, unknown>
  disabled: boolean
  onChange: (next: Record<string, unknown>) => void
}) {
  const { t } = useTranslation()
  const set = (name: string, v: unknown) => {
    const next = { ...values }
    if (v === undefined) delete next[name]
    else next[name] = v
    onChange(next)
  }
  if (!props.length) return <p className="text-ink-2">{t('graph.detail.no_properties')}</p>
  return (
    <div className="grid gap-s3">
      {props.map((p) =>
        p.type === 'bool' ? (
          <BoolField key={p.name} p={p} value={values[p.name]} disabled={disabled} onChange={(v) => set(p.name, v)} />
        ) : (
          <CommitField
            key={p.name}
            label={p.required ? `${p.name} *` : p.name}
            value={propText(values[p.name])}
            parse={(raw) => parseProp(p, raw)}
            onCommit={(v) => set(p.name, v)}
            disabled={disabled}
            mono={p.type !== 'string' || /id|hash|ip|fqdn|url|email/i.test(p.name)}
            rows={p.type === 'json' ? 3 : undefined}
          />
        ),
      )}
    </div>
  )
}

function BoolField({ p, value, disabled, onChange }: { p: EntityProperty; value: unknown; disabled: boolean; onChange: (v: boolean) => void }) {
  const id = useId()
  return (
    <div className="flex items-center gap-s2">
      <input
        id={id}
        type="checkbox"
        checked={value === true}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        onKeyDown={(e) => e.stopPropagation()}
        className="size-4 accent-[var(--accent)]"
      />
      <label htmlFor={id} className="text-13 font-medium">
        {p.name}
      </label>
    </div>
  )
}
