import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { runErrorText } from './runError'
import { useRuns } from './runs'

/** Aviso de la fuente (PROMPT §6.1): se acepta la primera vez y queda en la auditoría. */
export function DisclaimerDialog() {
  const { t } = useTranslation()
  const pending = useRuns((s) => s.pendingDisclaimer)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const close = () => {
    setError(null)
    useRuns.getState().askDisclaimer(null)
  }
  const accept = async () => {
    if (!pending) return
    setBusy(true)
    setError(null)
    try {
      await useRuns.getState().run(pending.t, pending.ids, pending.limit, true)
      close()
    } catch (e) {
      setError(runErrorText(t, e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open={pending !== null} title={t('transforms.disclaimer_title', { name: pending?.t.display_name ?? '' })} onClose={() => !busy && close()}>
      <div className="grid gap-s4">
        <p className="whitespace-pre-line text-14">{pending?.t.disclaimer}</p>
        {pending?.t.personal_data && <Alert kind="info">{t('transforms.personal_data_hint')}</Alert>}
        <p className="text-13 text-ink-2">{t('transforms.disclaimer_once')}</p>
        {error && <Alert>{error}</Alert>}
        <div className="flex justify-end gap-s2">
          <Button onClick={close} disabled={busy}>
            {t('common.cancel')}
          </Button>
          <Button variant="primary" loading={busy} onClick={() => void accept()}>
            {t('transforms.accept_run')}
          </Button>
        </div>
      </div>
    </Dialog>
  )
}
