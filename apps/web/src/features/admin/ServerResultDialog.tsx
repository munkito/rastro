import { CheckCircle2, TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import type { ManifestRead, TestResult } from './remoteApi'

export type ServerResult = { kind: 'manifest'; name: string; data: ManifestRead } | { kind: 'test'; name: string; data: TestResult }

/** Resultado de «Leer manifiesto» (transforms aceptados y avisos por transform) o de «Probar». */
export function ServerResultDialog({ result, onClose }: { result: ServerResult; onClose: () => void }) {
  const { t } = useTranslation()
  const warnings = (result.data.warnings ?? []).filter(Boolean)
  return (
    <Dialog open wide title={t(result.kind === 'manifest' ? 'remote.result.manifest_title' : 'remote.result.test_title', { name: result.name })} onClose={onClose}>
      {result.kind === 'test' &&
        (result.data.ok ? (
          <Alert kind="ok" className="mb-s3">
            {t('remote.result.test_ok', { count: result.data.transforms })}
          </Alert>
        ) : (
          <Alert className="mb-s3">
            <p>{t('remote.result.test_failed')}</p>
            <details className="mt-s1 text-13">
              <summary className="cursor-pointer">{t('remote.details')}</summary>
              <p>{result.data.error ?? t('errors.unknown')}</p>
              {result.data.status !== null && <p className="font-mono">{t('remote.result.status', { status: result.data.status })}</p>}
            </details>
          </Alert>
        ))}
      {result.kind === 'manifest' && <Accepted data={result.data} />}
      {warnings.length > 0 && (
        <section aria-labelledby="remote-warnings" className="mb-s3">
          <h3 id="remote-warnings" className="mb-s1 flex items-center gap-s1 text-14 font-semibold text-warn">
            <TriangleAlert size={16} strokeWidth={1.75} aria-hidden />
            {t('remote.result.warnings', { count: warnings.length })}
          </h3>
          <ul className="list-disc pl-s4 text-14">
            {warnings.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </section>
      )}
      <div className="flex justify-end">
        <Button variant="secondary" onClick={onClose}>
          {t('remote.close')}
        </Button>
      </div>
    </Dialog>
  )
}

function Accepted({ data }: { data: ManifestRead }) {
  const { t } = useTranslation()
  const list = data.manifest?.transforms ?? []
  return (
    <section aria-labelledby="remote-accepted" className="mb-s3">
      <h3 id="remote-accepted" className="mb-s1 flex items-center gap-s1 text-14 font-semibold text-ok">
        <CheckCircle2 size={16} strokeWidth={1.75} aria-hidden />
        {t('remote.result.accepted', { count: list.length })}
      </h3>
      {list.length === 0 ? (
        <p className="text-14 text-ink-2">{t('remote.result.none_accepted')}</p>
      ) : (
        <ul className="text-14">
          {list.map((x) => (
            <li key={x.id} className="py-px">
              <span className="font-medium">{x.display_name ?? x.id}</span> <span className="font-mono text-13 text-ink-2">remote.{data.name}.{x.id}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
