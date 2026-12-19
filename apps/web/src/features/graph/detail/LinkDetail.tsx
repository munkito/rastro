import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { DIRECTIONS, LINK_STYLES } from '../bookmarks'
import { useGraphStore } from '../store'
import type { Link } from '../sync/types'
import { CommitField, Section, SelectField } from './fields'
import { Provenance } from './Provenance'
import { useDraft } from './useDraft'

const MAX_LABEL = 200
const COLOR = /^#[0-9a-fA-F]{6}$/

/** Detalle de un enlace (F1-14): etiqueta, dirección, estilo, grosor y color, con `update_link`. */
export function LinkDetail({ link }: { link: Link }) {
  const { t } = useTranslation()
  const model = useGraphStore((s) => s.engine?.model)
  const readOnly = useGraphStore((s) => s.readOnly)
  const patch = useGraphStore((s) => s.patchLinks)
  const ends = [link.source_id, link.target_id].map((id) => model?.entities.get(id)?.value ?? id)
  const set = (p: Partial<Link>) => patch([link.id], p)
  const colored = link.color && COLOR.test(link.color)
  return (
    <div className="grid gap-s3">
      <dl className="grid gap-s1">
        <dt className="text-13 text-ink-2">{t('graph.detail.link_between')}</dt>
        <dd className="break-all font-mono text-13">
          {ends[0]} → {ends[1]}
        </dd>
        {link.count > 1 && <dd className="text-13 text-ink-2">{t('graph.detail.link_count', { count: link.count })}</dd>}
      </dl>
      <Section title={t('graph.provenance.title')}>
        <Provenance items={link.provenance} kind="link" />
      </Section>
      <CommitField
        label={t('graph.detail.link_label')}
        value={link.label}
        disabled={readOnly}
        parse={(raw) => (raw.length > MAX_LABEL ? { ok: false, error: 'long' } : { ok: true, value: raw.trim() })}
        onCommit={(v) => set({ label: v as string })}
      />
      <div className="grid grid-cols-2 gap-s2">
        <SelectField
          label={t('graph.detail.link_direction')}
          value={link.direction as (typeof DIRECTIONS)[number]}
          disabled={readOnly}
          options={DIRECTIONS.map((d) => ({ value: d, label: t(`graph.link.direction.${d}`) }))}
          onChange={(direction) => set({ direction })}
        />
        <SelectField
          label={t('graph.detail.link_style')}
          value={link.style as (typeof LINK_STYLES)[number]}
          disabled={readOnly}
          options={LINK_STYLES.map((d) => ({ value: d, label: t(`graph.link.style.${d}`) }))}
          onChange={(style) => set({ style })}
        />
        <SelectField
          label={t('graph.detail.link_thickness')}
          value={String(link.thickness)}
          disabled={readOnly}
          options={Array.from({ length: 10 }, (_, i) => ({ value: String(i + 1), label: String(i + 1) }))}
          onChange={(v) => set({ thickness: Number(v) })}
        />
        <ColorField value={colored ? link.color! : null} disabled={readOnly} onCommit={(c) => set({ color: c })} />
      </div>
    </div>
  )
}

/** El selector nativo emite un cambio por cada movimiento: se agrupan en uno a los 400 ms o al salir. */
function ColorField({ value, disabled, onCommit }: { value: string | null; disabled: boolean; onCommit: (c: string | null) => void }) {
  const { t } = useTranslation()
  const [draft, setDraft] = useDraft(value ?? '#7d8796')
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)
  const send = (c: string) => {
    clearTimeout(timer.current)
    if (c !== value) onCommit(c)
  }
  return (
    <div className="grid gap-s1">
      <label htmlFor="link-color" className="text-13 font-medium">
        {t('graph.detail.link_color')}
      </label>
      <div className="flex items-center gap-s2">
        <input
          id="link-color"
          type="color"
          value={draft}
          disabled={disabled}
          onChange={(e) => {
            setDraft(e.target.value)
            clearTimeout(timer.current)
            const c = e.target.value
            timer.current = setTimeout(() => send(c), 400)
          }}
          onBlur={() => send(draft)}
          onKeyDown={(e) => e.stopPropagation()}
          className="h-8 w-12 rounded-sm border border-line-strong bg-panel"
        />
        {value && !disabled && (
          <button type="button" onClick={() => onCommit(null)} className="text-13 text-accent underline">
            {t('graph.detail.link_color_reset')}
          </button>
        )}
      </div>
    </div>
  )
}
