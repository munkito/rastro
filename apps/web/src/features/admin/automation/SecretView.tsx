import '@/features/machines/automationTexts'
import { useRef, useState } from 'react'
import { Copy } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'

/**
 * El secreto de un webhook, mostrado una sola vez en un campo de solo lectura (DESIGN_SYSTEM §17.2). Solo vive en
 * las propiedades de este componente: nunca pasa por la caché de TanStack Query.
 */
export function SecretView({ secret, onClose }: { secret: string; onClose: () => void }) {
  const { t } = useTranslation()
  const [copied, setCopied] = useState<'ok' | 'fail' | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const copy = async () => {
    input.current?.select()
    try {
      await navigator.clipboard.writeText(secret)
      setCopied('ok')
    } catch {
      setCopied('fail')
    }
  }
  return (
    <div className="flex flex-col gap-s3 text-14">
      <Alert kind="info">{t('automation.webhooks.secret_once')}</Alert>
      <div>
        <label htmlFor="webhook-secret" className="text-13 font-medium">
          {t('automation.webhooks.secret')}
        </label>
        <div className="mt-s1 flex gap-s2">
          <input
            id="webhook-secret"
            ref={input}
            readOnly
            value={secret}
            onFocus={(e) => e.currentTarget.select()}
            className="min-h-[44px] min-w-0 flex-1 rounded-sm border border-line-strong bg-panel px-s2 font-mono text-13 pointer-fine:h-8 pointer-fine:min-h-0"
          />
          <Button onClick={() => void copy()}>
            <Copy size={16} strokeWidth={1.75} aria-hidden />
            {t('automation.webhooks.copy')}
          </Button>
        </div>
        <p role="status" className="mt-s1 min-h-5 text-13 text-ink-2">
          {copied === 'ok' ? t('automation.webhooks.copied') : copied === 'fail' ? t('automation.webhooks.copy_failed') : ''}
        </p>
      </div>
      <p className="text-13 text-ink-2">{t('automation.webhooks.signature_help')}</p>
      <div className="flex justify-end">
        <Button variant="primary" onClick={onClose}>
          {t('automation.webhooks.done')}
        </Button>
      </div>
    </div>
  )
}
