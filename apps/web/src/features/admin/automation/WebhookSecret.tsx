import '@/features/machines/automationTexts'
import { useTranslation } from 'react-i18next'
import { SecretView } from '@/ui/SecretView'
import type { SecretExit } from '@/ui/SecretView'

export { useSecretExit } from '@/ui/SecretView'

/** El secreto de un webhook, mostrado una sola vez, con la nota sobre la firma. */
export function WebhookSecret({ secret, exit }: { secret: string; exit: SecretExit }) {
  const { t } = useTranslation()
  const w = 'automation.webhooks.'
  return (
    <SecretView
      secret={secret}
      exit={exit}
      labels={{
        once: t(`${w}secret_once`),
        field: t(`${w}secret`),
        copy: t(`${w}copy`),
        copied: t(`${w}copied`),
        copyFailed: t(`${w}copy_failed`),
        done: t(`${w}done`),
        exitQuestion: t(`${w}exit_question`),
        exitText: t(`${w}exit_text`),
        exitKeep: t(`${w}exit_keep`),
        exitClose: t(`${w}exit_close`),
      }}
    >
      <details className="text-13 text-ink-2">
        <summary className="inline-flex min-h-[44px] cursor-pointer items-center text-ink underline pointer-fine:min-h-6">{t(`${w}details`)}</summary>
        <p className="mt-s1">{t(`${w}signature_help`)}</p>
      </details>
    </SecretView>
  )
}
