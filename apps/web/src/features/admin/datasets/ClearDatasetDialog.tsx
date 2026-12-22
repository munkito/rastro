import { useRef } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { errorText } from '@/lib/errors'
import { ApiError } from '@/lib/api'
import { clearDataset, DATASETS_KEY } from './api'

/** Patrón destructivo: nombra el conjunto y los registros; el foco empieza en «Cancelar» y vuelve al botón que lo abrió. */
export function ClearDatasetDialog({ open, id, name, records, onClose }: { open: boolean; id: string; name: string; records: number; onClose: () => void }) {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const cancel = useRef<HTMLButtonElement>(null)
  const clear = useMutation({
    mutationFn: () => clearDataset(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: DATASETS_KEY })
      onClose()
    },
  })
  const running = clear.error instanceof ApiError && clear.error.code === 'dataset_running'
  const close = () => {
    clear.reset()
    onClose()
  }
  return (
    <Dialog open={open} title={t('datasets.clear.title', { name })} onClose={close} initialFocus={cancel}>
      <p className="mb-s3 text-14">{t('datasets.clear.confirm', { name, n: records.toLocaleString(i18n.language) })}</p>
      <p className="mb-s3 text-13 text-ink-2">{t('datasets.clear.note')}</p>
      {clear.error ? <Alert className="mb-s3">{running ? t('datasets.errors.running') : errorText(t, clear.error)}</Alert> : null}
      <div className="flex justify-end gap-s2">
        <Button ref={cancel} variant="ghost" onClick={close}>
          {t('common.cancel')}
        </Button>
        <Button variant="danger" loading={clear.isPending} onClick={() => clear.mutate()}>
          {t('datasets.clear.action')}
        </Button>
      </div>
    </Dialog>
  )
}
