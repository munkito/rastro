import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TriangleAlert } from 'lucide-react'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { checkbox } from './styles'

/** Opciones del `.rastro`: las evidencias (respuestas en bruto) van desmarcadas y con aviso de datos personales. */
export function ExportDialog({ open, onClose, onExport }: { open: boolean; onClose: () => void; onExport: (evidences: boolean) => void }) {
  const { t } = useTranslation()
  const [evidences, setEvidences] = useState(false)
  const close = () => {
    setEvidences(false)
    onClose()
  }
  return (
    <Dialog open={open} title={t('importexport.export.title')} onClose={close}>
      <form
        className="flex flex-col gap-s4"
        onSubmit={(e) => {
          e.preventDefault()
          onExport(evidences)
          close()
        }}
      >
        <p className="text-14 text-ink-2">{t('importexport.export.intro')}</p>
        <label className="flex items-start gap-s2 text-14">
          <input type="checkbox" className={`${checkbox} mt-px`} checked={evidences} onChange={(e) => setEvidences(e.target.checked)} />
          <span>{t('importexport.export.evidences')}</span>
        </label>
        <p className="flex items-start gap-s2 text-13 text-warn">
          <TriangleAlert size={16} strokeWidth={1.75} className="mt-px shrink-0" aria-hidden />
          <span>{t('importexport.export.evidences_warning')}</span>
        </p>
        <div className="flex gap-s2">
          <Button type="submit" variant="primary" size="lg">
            {t('importexport.export.confirm')}
          </Button>
          <Button size="lg" onClick={close}>
            {t('common.cancel')}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
