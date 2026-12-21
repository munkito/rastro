import '@/features/machines/automationTexts'
import { useEffect, useRef, useState } from 'react'
import { Copy } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'

/**
 * Salida protegida de la ventana del secreto: Escape no lo destruye, pide confirmación en línea («¿Ya lo has
 * copiado?»). Una segunda pulsación de Escape vuelve al secreto.
 */
export function useSecretExit(finish: () => void) {
  const [asking, setAsking] = useState(false)
  return { asking, finish, request: () => setAsking((a) => !a), keep: () => setAsking(false) }
}
export type SecretExit = ReturnType<typeof useSecretExit>

/**
 * El secreto de un webhook, mostrado una sola vez en un campo de solo lectura (DESIGN_SYSTEM §17.2). Solo vive en
 * las propiedades de este componente: nunca pasa por la caché de TanStack Query.
 */
export function SecretView({ secret, exit }: { secret: string; exit: SecretExit }) {
  const { t } = useTranslation()
  const [copied, setCopied] = useState<'ok' | 'fail' | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const keepBtn = useRef<HTMLButtonElement>(null)
  const asked = useRef(false)
  // el botón que tenía el foco desaparece al llegar el secreto: el foco pasa al campo del secreto
  useEffect(() => input.current?.focus(), [])
  useEffect(() => {
    if (exit.asking) keepBtn.current?.focus()
    else if (asked.current) input.current?.focus()
    asked.current = exit.asking
  }, [exit.asking])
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
      <details className="text-13 text-ink-2">
        <summary className="inline-flex min-h-[44px] cursor-pointer items-center text-ink underline pointer-fine:min-h-6">{t('automation.webhooks.details')}</summary>
        <p className="mt-s1">{t('automation.webhooks.signature_help')}</p>
      </details>
      {exit.asking && (
        <div role="group" aria-labelledby="secret-exit-q" className="rounded-md border border-warn p-s3">
          <p id="secret-exit-q" className="font-medium">
            {t('automation.webhooks.exit_question')}
          </p>
          <p className="mt-s1 text-13 text-ink-2">{t('automation.webhooks.exit_text')}</p>
          <div className="mt-s2 flex flex-wrap justify-end gap-s2">
            <Button ref={keepBtn} variant="primary" onClick={exit.keep}>
              {t('automation.webhooks.exit_keep')}
            </Button>
            <Button onClick={exit.finish}>{t('automation.webhooks.exit_close')}</Button>
          </div>
        </div>
      )}
      <div className="flex justify-end">
        <Button variant="primary" onClick={exit.finish}>
          {t('automation.webhooks.done')}
        </Button>
      </div>
    </div>
  )
}
