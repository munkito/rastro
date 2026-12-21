import '@/features/machines/automationTexts'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ApiError } from '@/lib/api'
import { useAction } from '@/lib/useAction'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { rotateWebhook } from './api'
import type { Webhook } from './api'
import { WebhookSecret, useSecretExit } from './WebhookSecret'

/** Rotar el secreto: pide confirmación (el anterior deja de valer) y enseña el nuevo una sola vez. */
export function WebhookRotateDialog({ hook, onClose }: { hook: Webhook; onClose: () => void }) {
  const { t } = useTranslation()
  const [secret, setSecret] = useState<string | null>(null)
  const rotate = useAction(rotateWebhook)
  const cancel = useRef<HTMLButtonElement>(null)
  const finish = () => {
    setSecret(null)
    onClose()
  }
  const exit = useSecretExit(finish)
  return (
    <Dialog open title={t(secret ? 'automation.webhooks.rotated_title' : 'automation.webhooks.rotate_title', { name: hook.name })} onClose={secret ? exit.request : finish} initialFocus={cancel}>
      {secret ? (
        <WebhookSecret secret={secret} exit={exit} />
      ) : (
        <div className="flex flex-col gap-s3 text-14">
          <p>{t('automation.webhooks.rotate_text', { name: hook.name })}</p>
          {rotate.error ? <Alert>{t(`automation.errors.${rotate.error instanceof ApiError ? rotate.error.code : 'unknown'}`, { defaultValue: t('automation.errors.unknown') })}</Alert> : null}
          <div className="flex justify-end gap-s2">
            <Button ref={cancel} onClick={finish}>
              {t('common.cancel')}
            </Button>
            <Button
              variant="danger"
              loading={rotate.pending}
              onClick={async () => {
                const r = await rotate.run(hook.id)
                if (r.ok) setSecret(r.value.secret)
              }}
            >
              {t('automation.webhooks.rotate')}
            </Button>
          </div>
        </div>
      )}
    </Dialog>
  )
}
