import { Plus, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { EntityType } from '@/lib/catalog.generated'
import { Button } from '@/ui/Button'
import { OVERLAY_KINDS, OVERLAY_POSITIONS } from '../bookmarks'
import type { Overlay } from '../sync/types'
import { CommitField, SelectField } from './fields'

const MAX_OVERLAYS = 8
const MAX_OVERLAY_VALUE = 200

/** Overlays de la entidad (hasta 8): color, texto o icono del catálogo en una posición del nodo. */
export function OverlaysEditor({
  overlays,
  types,
  disabled,
  onChange,
}: {
  overlays: Overlay[]
  types: EntityType[]
  disabled: boolean
  onChange: (next: Overlay[]) => void
}) {
  const { t } = useTranslation()
  const put = (i: number, o: Overlay) => onChange(overlays.map((x, j) => (j === i ? o : x)))
  return (
    <div className="grid gap-s3">
      {overlays.length === 0 && <p className="text-ink-2">{t('graph.detail.overlays_empty')}</p>}
      {overlays.map((o, i) => (
        <fieldset key={i} className="grid gap-s2 rounded-md border border-line p-s2">
          <legend className="px-s1 text-12 text-ink-2">{t('graph.detail.overlay_n', { n: i + 1 })}</legend>
          <div className="grid grid-cols-2 gap-s2">
            <SelectField
              label={t('graph.detail.overlay_kind')}
              value={o.kind}
              disabled={disabled}
              options={OVERLAY_KINDS.map((k) => ({ value: k, label: t(`graph.overlay.kind.${k}`) }))}
              // un icono solo puede ser un id del catálogo: al cambiar a `image` se parte de uno válido
              onChange={(kind) => put(i, { ...o, kind, value: kind === 'image' ? (types[0]?.icon ?? '') : kind === 'color' ? '#e5484d' : '' })}
            />
            <SelectField
              label={t('graph.detail.overlay_position')}
              value={o.position}
              disabled={disabled}
              options={OVERLAY_POSITIONS.map((p) => ({ value: p, label: t(`graph.overlay.position.${p}`) }))}
              onChange={(position) => put(i, { ...o, position })}
            />
          </div>
          {o.kind === 'image' ? (
            <SelectField
              label={t('graph.detail.overlay_value')}
              value={o.value}
              disabled={disabled}
              options={types.map((ty) => ({ value: ty.icon, label: ty.display_name }))}
              onChange={(value) => put(i, { ...o, value })}
            />
          ) : (
            <CommitField
              label={t('graph.detail.overlay_value')}
              value={o.value}
              mono={o.kind === 'color'}
              disabled={disabled}
              parse={(raw) => {
                const v = raw.trim()
                if (!v) return { ok: false, error: 'required' }
                if (v.length > MAX_OVERLAY_VALUE) return { ok: false, error: 'long' }
                if (o.kind === 'color' && !/^#[0-9a-fA-F]{3,8}$/.test(v)) return { ok: false, error: 'pattern' }
                return { ok: true, value: v }
              }}
              onCommit={(v) => put(i, { ...o, value: String(v) })}
            />
          )}
          {!disabled && (
            <Button variant="ghost" className="self-start" onClick={() => onChange(overlays.filter((_, j) => j !== i))}>
              <Trash2 size={16} strokeWidth={1.75} aria-hidden />
              {t('graph.detail.overlay_remove', { n: i + 1 })}
            </Button>
          )}
        </fieldset>
      ))}
      {!disabled && (
        <Button
          className="self-start"
          disabled={overlays.length >= MAX_OVERLAYS}
          onClick={() => onChange([...overlays, { kind: 'text', position: 'ne', value: '!' }])}
        >
          <Plus size={16} strokeWidth={1.75} aria-hidden />
          {t('graph.detail.overlay_add')}
        </Button>
      )}
    </div>
  )
}
