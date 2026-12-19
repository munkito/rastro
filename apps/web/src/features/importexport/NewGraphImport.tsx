import { useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { FilePlus2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { createGraph } from '../cases/api'
import { ImportDialog } from './ImportDialog'
import { graphNameOf } from './mapping'
import { IMPORT_ACCEPT } from './types'

/** Crea un grafo con el nombre del fichero (y «(2)», «(3)»… si ya existe) y abre en él el asistente de importación. */
async function createNamed(caseId: string, base: string) {
  for (let n = 1; ; n++) {
    const name = n === 1 ? base : `${base} (${n})`.slice(-200)
    try {
      return await createGraph(caseId, name)
    } catch (e) {
      if (!(e instanceof ApiError && e.code === 'name_taken') || n >= 50) throw e
    }
  }
}

export function NewGraphImport({ caseId }: { caseId: string }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [target, setTarget] = useState<{ graphId: string; file: File } | null>(null)

  const pick = async (file: File | undefined) => {
    if (!file) return
    setBusy(true)
    setError(null)
    try {
      const g = await createNamed(caseId, graphNameOf(file.name))
      setTarget({ graphId: g.id, file })
      void qc.invalidateQueries({ queryKey: ['graphs', caseId] })
    } catch (e) {
      setError(e ?? new Error('create'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <Button loading={busy} onClick={() => input.current?.click()}>
        <FilePlus2 size={16} strokeWidth={1.75} aria-hidden />
        {t('importexport.new_graph.button')}
      </Button>
      <input
        ref={input}
        type="file"
        aria-label={t('importexport.new_graph.file')}
        accept={IMPORT_ACCEPT}
        tabIndex={-1}
        className="sr-only"
        onChange={(e) => {
          void pick(e.target.files?.[0])
          e.target.value = ''
        }}
      />
      {error != null && (
        <Alert className="w-full">
          <p>{t('importexport.new_graph.create_error')}</p>
          <p>{errorText(t, error)}</p>
        </Alert>
      )}
      <ImportDialog
        open={target !== null}
        graphId={target?.graphId ?? ''}
        initialFile={target?.file ?? null}
        openHref={target ? `/cases/${caseId}/graphs/${target.graphId}` : undefined}
        onClose={() => {
          setTarget(null)
          void qc.invalidateQueries({ queryKey: ['graphs', caseId] })
        }}
      />
    </>
  )
}
