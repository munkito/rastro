import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { TriangleAlert } from 'lucide-react'
import { useTheme } from '@/app/theme'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { checkbox } from '../importexport/styles'
import { SVG_MAX_NODES, type ImageOptions } from './exportImage'

const radio = 'size-5 shrink-0 accent-[var(--accent)]'

export function Choice<V extends string>({ legend, name, value, options, onChange }: { legend: string; name: string; value: V; options: { v: V; label: ReactNode; disabled?: boolean }[]; onChange: (v: V) => void }) {
  return (
    <fieldset className="flex flex-col gap-s2">
      <legend className="mb-s1 text-13 font-medium text-ink-2">{legend}</legend>
      {options.map((o) => (
        <label key={o.v} className="flex min-h-[44px] items-center gap-s2 text-14 pointer-fine:min-h-0 has-[:disabled]:opacity-50">
          <input type="radio" className={radio} name={name} value={o.v} checked={value === o.v} disabled={o.disabled} onChange={() => onChange(o.v)} />
          <span>{o.label}</span>
        </label>
      ))}
    </fieldset>
  )
}

/** «Exportar imagen»: formato, alcance, leyenda y fondo. `visible`: entidades que saldrían (para el tope del SVG). */
export function ImageDialog({ open, visible, onClose, onExport }: { open: boolean; visible: number; onClose: () => void; onExport: (o: ImageOptions) => void }) {
  const { t } = useTranslation()
  const current = useTheme((s) => s.theme)
  const tooBig = visible > SVG_MAX_NODES
  const [format, setFormat] = useState<'png' | 'svg'>('png')
  const [scope, setScope] = useState<'graph' | 'view'>('graph')
  const [legend, setLegend] = useState(false)
  const [bg, setBg] = useState<'print' | 'current'>('print')
  useEffect(() => {
    if (open && tooBig) setFormat('png')
  }, [open, tooBig])
  return (
    <Dialog open={open} title={t('imageexport.title')} onClose={onClose}>
      <form
        className="flex flex-col gap-s4"
        onSubmit={(e) => {
          e.preventDefault()
          onExport({ format: tooBig ? 'png' : format, scope, legend, theme: bg === 'print' ? 'light' : current })
          onClose()
        }}
      >
        <Choice
          legend={t('imageexport.format')}
          name="image-format"
          value={format}
          onChange={setFormat}
          options={[
            { v: 'png', label: t('imageexport.png') },
            { v: 'svg', label: t('imageexport.svg'), disabled: tooBig },
          ]}
        />
        {tooBig && (
          <p className="flex items-start gap-s2 text-13 text-warn">
            <TriangleAlert size={16} strokeWidth={1.75} className="mt-px shrink-0" aria-hidden />
            <span>{t('imageexport.svg_too_big', { count: visible, max: SVG_MAX_NODES })}</span>
          </p>
        )}
        <Choice
          legend={t('imageexport.scope')}
          name="image-scope"
          value={scope}
          onChange={setScope}
          options={[
            { v: 'graph', label: t('imageexport.scope_graph') },
            { v: 'view', label: t('imageexport.scope_view') },
          ]}
        />
        <Choice
          legend={t('imageexport.background')}
          name="image-bg"
          value={bg}
          onChange={setBg}
          options={[
            { v: 'print', label: t('imageexport.bg_print') },
            { v: 'current', label: t('imageexport.bg_current') },
          ]}
        />
        <label className="flex min-h-[44px] items-center gap-s2 text-14 pointer-fine:min-h-0">
          <input type="checkbox" className={checkbox} checked={legend} onChange={(e) => setLegend(e.target.checked)} />
          <span>{t('imageexport.legend')}</span>
        </label>
        <p className="text-13 text-ink-2">{t('imageexport.audit_note')}</p>
        <div className="flex gap-s2">
          <Button type="submit" variant="primary" size="lg">
            {t('imageexport.confirm')}
          </Button>
          <Button size="lg" onClick={onClose}>
            {t('common.cancel')}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
