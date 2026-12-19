import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { Choice } from '../imageexport/ImageDialog'
import { checkbox } from '../importexport/styles'
import type { Classification, ReportFormat, ReportOptions } from './runReport'

export const REPORT_MAX_ENTITIES = 2000

/** «Generar informe»: formato, de qué (grafo o selección), idioma, marca de clasificación e imagen. */
export function ReportDialog({ open, selected, total, onClose, onGenerate }: { open: boolean; selected: number; total: number; onClose: () => void; onGenerate: (o: ReportOptions) => void }) {
  const { t, i18n } = useTranslation()
  const [format, setFormat] = useState<ReportFormat>('core.pdf')
  const [scope, setScope] = useState<'graph' | 'selection'>('graph')
  const [lang, setLang] = useState<'es' | 'en'>(i18n.language.startsWith('en') ? 'en' : 'es')
  const [classification, setClassification] = useState<Classification>('confidential')
  const [image, setImage] = useState(true)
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
        <Choice
          legend={t('report.format')}
          name="report-format"
          value={format}
          onChange={setFormat}
          options={[
            { v: 'core.pdf', label: 'PDF' },
            { v: 'core.docx', label: t('report.docx') },
          ]}
        />
        <Choice
          legend={t('report.scope')}
          name="report-scope"
          value={effective}
          onChange={setScope}
          options={[
            { v: 'graph', label: t('report.scope_graph', { count: total }) },
            { v: 'selection', label: selected ? t('report.scope_selection', { count: selected }) : t('report.scope_selection_none'), disabled: selected === 0 },
          ]}
        />
        <Choice
          legend={t('report.lang')}
          name="report-lang"
          value={lang}
          onChange={setLang}
          options={[
            { v: 'es', label: 'Español' },
            { v: 'en', label: 'English' },
          ]}
        />
        <Choice
          legend={t('report.classification')}
          name="report-classification"
          value={classification}
          onChange={setClassification}
          options={[
            { v: 'none', label: t('report.class_none') },
            { v: 'internal', label: t('report.class_internal') },
            { v: 'confidential', label: t('report.class_confidential') },
          ]}
        />
        <label className="flex min-h-[44px] items-center gap-s2 text-14 pointer-fine:min-h-0">
          <input type="checkbox" className={checkbox} checked={image} onChange={(e) => setImage(e.target.checked)} />
          <span>{t('report.image')}</span>
        </label>
        {tooMany ? (
          <p role="alert" className="text-13 text-err">
            {t('report.too_many', { count, max: REPORT_MAX_ENTITIES })}
          </p>
        ) : (
          <p className="text-13 text-ink-2">{t('report.note')}</p>
        )}
        <div className="flex gap-s2">
          <Button type="submit" variant="primary" size="lg" disabled={tooMany}>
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
