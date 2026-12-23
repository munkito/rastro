import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import type { EntityProperty } from '@/lib/catalog.generated'
import { CommitField } from './fields'
import { parseProp, propText } from './validate'

/** «whois_info» → «Whois info»: etiqueta legible cuando la propiedad no tiene traducción propia. */
export function humanize(name: string): string {
  const s = name.replace(/[_-]+/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').trim().toLowerCase()
  return s.charAt(0).toUpperCase() + s.slice(1)
}

/**
 * Propiedades del tipo (catálogo) con su validación. La propiedad que da el valor de la entidad no
 * está aquí: se edita en el campo «Valor». Vacío y no obligatorio quita la propiedad.
 */
export function PropertiesForm({
  props,
  values,
  disabled,
  builtin = false,
  onChange,
}: {
  props: EntityProperty[]
  values: Record<string, unknown>
  disabled: boolean
  /** El tipo es del catálogo propio: sus `validation` se aplican también aquí (ver `parseProp`). */
  builtin?: boolean
  onChange: (next: Record<string, unknown>) => void
}) {
  const { t, i18n } = useTranslation()
  // `graph.property.<nombre>` es opcional: sin él se muestra el nombre legible
  const label = (name: string) => (i18n.exists(`graph.property.${name}`) ? t(`graph.property.${name}`) : humanize(name))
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
          <BoolField key={p.name} label={label(p.name)} value={values[p.name]} disabled={disabled} onChange={(v) => set(p.name, v)} />
        ) : (
          <CommitField
            key={p.name}
            label={p.required ? `${label(p.name)} *` : label(p.name)}
            value={propText(values[p.name])}
            parse={(raw) => parseProp(p, raw, builtin)}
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

function BoolField({ label, value, disabled, onChange }: { label: string; value: unknown; disabled: boolean; onChange: (v: boolean) => void }) {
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
        {label}
      </label>
    </div>
  )
}
