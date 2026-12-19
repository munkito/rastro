import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CircleAlert } from 'lucide-react'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { RadioGroup } from '@/ui/RadioGroup'
import { checkRow } from '../imageexport/ImageDialog'
import { checkbox } from '../importexport/styles'
import type { Classification, ReportFormat, ReportOptions } from './runReport'

export const REPORT_MAX_ENTITIES = 2000

const uiLang = (lang: string): 'es' | 'en' => (lang.startsWith('en') ? 'en' : 'es')

/** «Generar informe»: formato, de qué (grafo o selección), idioma, marca de clasificación e imagen. */
export function ReportDialog({ open, selected, total, onClose, onGenerate }: { open: boolean; selected: number; total: number; onClose: () => void; onGenerate: (o: ReportOptions) => void }) {
  const { t, i18n } = useTranslation()
  const hint = useId()
  const [format, setFormat] = useState<ReportFormat>('core.pdf')
  const [scope, setScope] = useState<'graph' | 'selection'>('graph')
  const [lang, setLang] = useState<'es' | 'en'>(uiLang(i18n.language))
  const [classification, setClassification] = useState<Classification>('confidential')
  const [image, setImage] = useState(true)
  // al abrir, el idioma vuelve al de la interfaz (puede haber cambiado)
  useEffect(() => {
    if (open) setLang(uiLang(i18n.language))
  }, [open, i18n.language])
  const effective = selected === 0 ? 'graph' : scope
  const count = effective === 'graph' ? total : selected
  const tooMany = count > REPORT_MAX_ENTITIES
  return (
    <Dialog open={open} title={t('report.title')} onClose={onClose}>
      <form
        className="flex flex-col gap-s4"
        onSubmit={(e) => {
          e.preventDefault()
          if (tooMany) return
          onGenerate({ format, scope: effective, lang, classification, image })
          onClose()
        }}
      >
        <RadioGroup
          legend={t('report.format')}
          name="report-format"
          value={format}
          onChange={setFormat}
          inline
          options={[
            { v: 'core.pdf', label: 'PDF' },
            { v: 'core.docx', label: t('report.docx') },
          ]}
        />
        <RadioGroup
          legend={t('report.scope')}
          name="report-scope"
          value={effective}
          onChange={setScope}
          options={[
            { v: 'graph', label: t('report.scope_graph', { count: total }) },
            { v: 'selection', label: selected ? t('report.scope_selection', { count: selected }) : t('report.scope_selection_none'), disabled: selected === 0 },
          ]}
        />
        <RadioGroup
          legend={t('report.lang')}
          name="report-lang"
          value={lang}
          onChange={setLang}
          inline
          options={[
            { v: 'es', label: 'Español' },
            { v: 'en', label: 'English' },
          ]}
        />
        <RadioGroup
          legend={t('report.classification')}
          name="report-classification"
          value={classification}
          onChange={setClassification}
          inline
          options={[
            { v: 'none', label: t('report.class_none') },
            { v: 'internal', label: t('report.class_internal') },
            { v: 'confidential', label: t('report.class_confidential') },
          ]}
        />
        <label className={checkRow}>
          <input type="checkbox" className={checkbox} checked={image} onChange={(e) => setImage(e.target.checked)} />
          <span>{t('report.image')}</span>
        </label>
        {tooMany ? (
          <p id={hint} role="alert" className="flex items-start gap-s2 text-13 text-err">
            <CircleAlert size={16} strokeWidth={1.75} className="mt-px shrink-0" aria-hidden />
            <span>{t('report.too_many', { count, max: REPORT_MAX_ENTITIES })}</span>
          </p>
        ) : (
          <p id={hint} className="text-13 text-ink-2">
            {t('report.note')}
          </p>
        )}
        {/* en un móvil bajo, los botones siguen a la vista mientras se desplazan las opciones */}
        <div className="sticky -bottom-s6 -mx-s6 -mb-s6 flex gap-s2 border-t border-line bg-panel px-s6 py-s4">
          <Button type="submit" variant="primary" size="lg" disabled={tooMany} aria-describedby={hint}>
            {t('report.confirm')}
          </Button>
          <Button size="lg" onClick={onClose}>
            {t('common.cancel')}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
