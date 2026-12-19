import { Loader2, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { exportErrorText } from './importError'
import { useImportExport } from './store'

/** Aviso flotante de la exportación: preparando, descargado o el error (con cierre). */
export function ExportStatus() {
  const { t } = useTranslation()
  const { exporting, exportLabel, exportError, exportDone, set } = useImportExport()
  if (!exporting && exportError == null && !exportDone) return null
  const dismiss = () => set({ exportError: null, exportDone: null })
  return (
    <div className="fixed bottom-s3 right-s3 z-30 flex max-w-[calc(100%-1.5rem)] items-start gap-s1 sm:max-w-sm" data-canvas-overlay>
      <div className="min-w-0 flex-1">
        {exporting ? (
          <Alert kind="info">
            <span className="flex items-center gap-s2">
              <Loader2 size={16} strokeWidth={1.75} className="shrink-0 motion-safe:animate-spin" aria-hidden />
              {exportLabel ?? t('importexport.export.preparing')}
            </span>
          </Alert>
        ) : exportError != null ? (
          <Alert>
            <p className="font-medium">{t('importexport.export.error')}</p>
            <p>{exportErrorText(t, exportError)}</p>
          </Alert>
        ) : (
          <Alert kind="ok">{t('importexport.export.done', { name: exportDone ?? '' })}</Alert>
        )}
      </div>
      {!exporting && (
        <button
          type="button"
          aria-label={t('importexport.export.dismiss')}
          onClick={dismiss}
          className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md bg-panel text-ink shadow-float hover:bg-panel-2 pointer-fine:h-8 pointer-fine:min-h-0 pointer-fine:min-w-8"
        >
          <X size={16} strokeWidth={1.75} aria-hidden />
        </button>
      )}
    </div>
  )
}
