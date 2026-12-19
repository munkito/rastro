import { useEffect, useRef, useState, type DragEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Upload } from 'lucide-react'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { cn } from '@/ui/cn'
import { useCatalog } from '../graph/catalog'
import { importErrorText } from './importError'
import { MtgxMapping } from './MtgxMapping'
import { ProgressView } from './ProgressView'
import { SummaryView } from './SummaryView'
import { TableMapping } from './TableMapping'
import { IMPORT_ACCEPT, type ImportJob } from './types'
import { useImportFlow } from './useImportFlow'

/**
 * Importar un fichero en un grafo: elegir o soltar el fichero, mapeo si el formato lo pide, progreso y
 * resumen. `onFinished` corre una vez al terminar bien y dice si quedó apilado en deshacer.
 * `initialFile` lo sube nada más abrir (importar en un grafo nuevo). `openHref` añade «Abrir el grafo».
 */
export function ImportDialog({
  open,
  graphId,
  initialFile,
  openHref,
  onClose,
  onFinished,
}: {
  open: boolean
  graphId: string
  initialFile?: File | null
  openHref?: string
  onClose: () => void
  onFinished?: (job: ImportJob) => Promise<boolean> | boolean | void
}) {
  const { t } = useTranslation()
  const [undoable, setUndoable] = useState(false)
  const { state, upload, changeSheet, start, cancel, reset } = useImportFlow((job) => {
    void Promise.resolve(onFinished?.(job)).then((ok) => setUndoable(ok === true))
  })
  const types = useCatalog().data?.types
  const [over, setOver] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const sent = useRef<File | null>(null)

  // al abrir de nuevo, se parte de cero
  useEffect(() => {
    if (!open) return
    reset()
    setUndoable(false)
    sent.current = null
  }, [open, reset])
  useEffect(() => {
    if (!open || !initialFile || sent.current === initialFile) return
    sent.current = initialFile
    void upload(initialFile, graphId)
  }, [open, initialFile, graphId, upload])

  const { stage, job, preview, error } = state
  const busy = stage === 'uploading' || stage === 'starting'
  const close = () => {
    // en marcha no se cierra sin cancelar: se perdería el progreso; en el mapeo, cerrar es cancelar
    if (stage === 'running' || busy) return
    if (stage === 'mapping') void cancel()
    onClose()
  }
  const [name, setName] = useState('')
  const pick = (f: File | undefined) => {
    if (!f) return
    setName(f.name)
    void upload(f, graphId)
  }
  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setOver(false)
    if (!busy) pick(e.dataTransfer.files[0])
  }
  const table = job?.format === 'core.table'

  return (
    <Dialog open={open} title={t('importexport.import.title')} onClose={close} wide>
      <div className="flex flex-col gap-s4">
        {error != null && stage !== 'pick' && <Alert>{importErrorText(t, error)}</Alert>}

        {stage === 'pick' && (
          <>
            <p className="text-14 text-ink-2">{t('importexport.import.intro')}</p>
            <div
              onDragOver={(e) => {
                e.preventDefault()
                setOver(true)
              }}
              onDragLeave={() => setOver(false)}
              onDrop={onDrop}
              className={cn('flex flex-col items-center gap-s2 rounded-md border border-dashed p-s6 text-center', over ? 'border-accent bg-panel-2' : 'border-line-strong')}
            >
              <Upload size={24} strokeWidth={1.75} aria-hidden className="text-ink-2" />
              <p className="text-14">{t('importexport.import.drop')}</p>
              <Button variant="primary" onClick={() => input.current?.click()}>
                {t('importexport.import.choose')}
              </Button>
              <input
                ref={input}
                type="file"
                aria-label={t('importexport.import.file')}
                accept={IMPORT_ACCEPT}
                onChange={(e) => {
                  pick(e.target.files?.[0])
                  e.target.value = ''
                }}
                tabIndex={-1}
                className="sr-only"
              />
            </div>
            {error != null && <Alert>{importErrorText(t, error)}</Alert>}
          </>
        )}

        {stage === 'uploading' && (
          <p role="status" className="text-14">
            {t('importexport.import.uploading', { name: name || initialFile?.name || '' })}
          </p>
        )}

        {(stage === 'mapping' || stage === 'starting') && preview && job && (
          <>
            <p className="break-words text-14 font-medium">{t('importexport.map.title', { name: job.filename })}</p>
            {!types ? (
              <p role="status">{t('common.loading')}</p>
            ) : table ? (
              <TableMapping key={preview.sheet ?? ''} preview={preview} types={types} busy={stage === 'starting'} onSheet={(s) => void changeSheet(s)} onStart={(m) => void start(m)}>
                <Button disabled={busy} onClick={close}>{t('common.cancel')}</Button>
              </TableMapping>
            ) : (
              <MtgxMapping preview={preview} types={types} busy={stage === 'starting'} onStart={(m) => void start(m)}>
                <Button disabled={busy} onClick={close}>{t('common.cancel')}</Button>
              </MtgxMapping>
            )}
          </>
        )}

        {stage === 'running' && job && <ProgressView job={job} onCancel={() => void cancel()} />}
        {stage === 'finished' && job && <SummaryView job={job} undoable={undoable} />}

        <div className="flex flex-wrap gap-s2">
          {stage === 'finished' && (
            <>
              {job?.status === 'done' && openHref && (
                <Link to={openHref} className="inline-flex min-h-[44px] items-center justify-center rounded-md bg-accent px-s3 text-14 font-medium text-accent-ink hover:brightness-110 pointer-fine:h-8 pointer-fine:min-h-0">
                  {t('importexport.import.open_graph')}
                </Link>
              )}
              {!openHref && <Button onClick={reset}>{t('importexport.import.another')}</Button>}
              <Button variant={openHref && job?.status === 'done' ? 'secondary' : 'primary'} onClick={onClose}>
                {t('importexport.import.close')}
              </Button>
            </>
          )}
          {stage === 'pick' && <Button onClick={close}>{t('importexport.import.close')}</Button>}
        </div>
      </div>
    </Dialog>
  )
}
