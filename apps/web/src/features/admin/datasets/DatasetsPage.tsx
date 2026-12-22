import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Page, TableWrap, th } from '@/ui/Page'
import { errorText } from '@/lib/errors'
import { DatasetRow } from './DatasetRow'
import { DATASETS_KEY, listDatasets } from './api'
import type { DatasetList } from './api'

const COLS = ['name', 'state', 'updates', 'records', 'license'] as const
const POLL_MS = 3000
const QUEUED_POLL_MS = 30_000

/** «Conjuntos de datos» (`/admin/datasets`, DESIGN_SYSTEM §19): listas que Rastro descarga y consulta en local. */
export function DatasetsPage() {
  const { t } = useTranslation()
  const [polling, setPolling] = useState(false)
  const list = useQuery({
    queryKey: DATASETS_KEY,
    queryFn: listDatasets,
    refetchInterval: (q) => (polling || q.state.data?.items.some((d) => d.state === 'running') ? POLL_MS : false),
  })
  // tras encolar una actualización se consulta cada pocos segundos hasta que el worker la recoge (y un poco más)
  useEffect(() => {
    if (!polling) return
    const id = setTimeout(() => setPolling(false), QUEUED_POLL_MS)
    return () => clearTimeout(id)
  }, [polling])
  const data: DatasetList | undefined = list.data && Array.isArray(list.data.items) ? list.data : undefined
  const mail = data?.contact_email
  const missing = mail && mail.sources.length > 0 && (!mail.set || mail.invalid)
  return (
    <Page title={t('datasets.title')}>
      <p className="mb-s4 text-14 text-ink-2">{t('datasets.intro')}</p>
      {list.isLoading && (
        <p role="status" aria-busy="true" className="text-14 text-ink-2">
          {t('common.loading')}
        </p>
      )}
      {list.isError && (
        <Alert className="mb-s3">
          <p>{errorText(t, list.error)}</p>
          <Button variant="secondary" className="mt-s2" onClick={() => void list.refetch()}>
            {t('transforms.retry')}
          </Button>
        </Alert>
      )}
      {data && !data.datasets_enabled && (
        <Alert kind="info" className="mb-s3">
          {t('datasets.globally_off')}
        </Alert>
      )}
      {data && missing && (
        <Alert kind="warn" className="mb-s3">
          <p className="font-medium">{t(mail.invalid ? 'datasets.contact.invalid_title' : 'datasets.contact.missing_title')}</p>
          <p>{t('datasets.contact.body', { sources: mail.sources.map((s) => s.name).join(', ') })}</p>
        </Alert>
      )}
      {data && data.items.length === 0 && <p className="text-14 text-ink-2">{t('datasets.empty')}</p>}
      {data && data.items.length > 0 && (
        <TableWrap label={t('datasets.title')} cards>
          <thead>
            <tr>
              {COLS.map((c) => (
                <th key={c} className={th}>
                  {t(`datasets.col.${c}`)}
                </th>
              ))}
              <th className={th}>
                <span className="sr-only">{t('datasets.col.actions')}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((d) => (
              <DatasetRow key={d.id} d={d} onQueued={() => setPolling(true)} />
            ))}
          </tbody>
        </TableWrap>
      )}
    </Page>
  )
}
