import { Pin, PinOff } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge } from '@/ui/Badge'
import { Button } from '@/ui/Button'
import { CATEGORY_COLORS, typeName, UNKNOWN_COLOR } from '../catalog'
import { useGraphStore } from '../store'
import type { Entity } from '../sync/types'
import { ENTITY_TYPE_IDS } from '@/lib/catalog.generated'
import { BookmarkPicker, WeightField } from './BookmarkWeight'
import { CommitField, Section } from './fields'
import { NoteEditor } from './NoteEditor'
import { OverlaysEditor } from './OverlaysEditor'
import { PropertiesForm } from './PropertiesForm'
import { Provenance } from './Provenance'
import { TypedBlock } from './typed/TypedBlock'
import { parseProp } from './validate'

/** Detalle completo de una entidad (F1-14). Cada campo guarda con un `update_entity`, que se puede deshacer. */
export function EntityDetail({ entity: e }: { entity: Entity }) {
  const { t, i18n } = useTranslation()
  const types = useGraphStore((s) => s.types)
  const readOnly = useGraphStore((s) => s.readOnly)
  const patch = useGraphStore((s) => s.patchEntities)
  const ty = types[e.type_id]
  const set = (p: Partial<Entity>) => patch([e.id], p)
  const valueProp = ty?.properties.find((p) => p.name === ty.value_property)
  // tipos del catálogo propio (generado de plugins/core): sus expresiones de validación se aplican también aquí
  const builtin = (ENTITY_TYPE_IDS as readonly string[]).includes(e.type_id)
  // `value` viene heredado de rastro.Unknown y no es de los subtipos: solo es el campo «Valor» si lo declara `value_property`
  const others = (ty?.properties ?? []).filter((p) => p.name !== ty?.value_property && (p.name !== 'value' || ty?.value_property === 'value'))
  const color = ty ? CATEGORY_COLORS[ty.category] : UNKNOWN_COLOR
  const when = (d?: string) => (d && !Number.isNaN(Date.parse(d)) ? new Date(d).toLocaleString(i18n.language) : null)
  return (
    <div className="grid gap-s3">
      <div className="flex flex-wrap items-center gap-s2">
        <Badge color={color}>{ty ? typeName(ty, i18n.language) : e.type_id}</Badge>
        {e.pinned && <Badge>{t('graph.detail.pinned')}</Badge>}
        {e.provisional && <span className="text-13 text-warn">{t('graph.detail.provisional')}</span>}
      </div>
      <CommitField
        label={t('graph.detail.value')}
        value={e.value}
        mono
        disabled={readOnly}
        parse={(raw) =>
          valueProp ? parseProp({ ...valueProp, required: true }, raw, builtin) : raw.trim() && raw.length <= 2048 ? { ok: true, value: raw.trim() } : { ok: false, error: raw.trim() ? 'long' : 'required' }
        }
        onCommit={(v) => set({ value: v as string })}
      />
      {/* La procedencia va arriba: es lo que se consulta al revisar una entidad (F2, «procedencia visible») */}
      <Section title={t('graph.provenance.title')}>
        <Provenance items={e.provenance} />
      </Section>
      {/* F6c: lo que ya trajeron los transforms, según el tipo, y «Consultar esta entidad» */}
      <TypedBlock entity={e} />
      <Button
        className="self-start"
        disabled={readOnly}
        aria-pressed={e.pinned}
        onClick={() => set({ pinned: !e.pinned })}
      >
        {e.pinned ? <PinOff size={16} strokeWidth={1.75} aria-hidden /> : <Pin size={16} strokeWidth={1.75} aria-hidden />}
        {e.pinned ? t('graph.toolbar.unpin_one') : t('graph.toolbar.pin_one')}
      </Button>
      <Section title={t('graph.detail.properties')}>
        <PropertiesForm props={others} values={e.properties} disabled={readOnly} builtin={builtin} onChange={(properties) => set({ properties })} />
      </Section>
      <Section title={t('graph.detail.marks')}>
        <BookmarkPicker value={e.bookmark} disabled={readOnly} onChange={(bookmark) => set({ bookmark })} />
        <WeightField value={e.weight} disabled={readOnly} onChange={(weight) => set({ weight })} />
      </Section>
      <Section title={t('graph.detail.overlays')}>
        <OverlaysEditor
          overlays={e.overlays}
          types={Object.values(types)}
          disabled={readOnly}
          onChange={(overlays) => set({ overlays })}
        />
      </Section>
      <Section title={t('graph.detail.note')}>
        <NoteEditor note={e.note} disabled={readOnly} onSave={(note) => set({ note })} />
      </Section>
      {(e.created_by || e.created_at) && (
        <p className="text-12 text-ink-2">
          {t('graph.detail.created', { who: e.created_by ?? t('common.none'), when: when(e.created_at) ?? t('common.none') })}
        </p>
      )}
    </div>
  )
}
