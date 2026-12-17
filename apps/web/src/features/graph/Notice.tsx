import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { useGraphStore } from './store'

/** Aviso de lo que se descartó o rechazó. Los errores no se cierran solos (DESIGN_SYSTEM §7). */
export function NoticeToast() {
  const { t } = useTranslation()
  const n = useGraphStore((s) => s.notice)
  const dismiss = useGraphStore((s) => s.dismissNotice)
  if (!n) return null
  const text =
    n.code === 'rejected'
      ? t('graph.notice.rejected', { message: n.message })
      : n.code === 'fatal'
        ? t('graph.notice.fatal', { detail: n.detail })
        : n.code === 'undo_failed'
          ? t('graph.notice.undo_failed')
          : t('graph.notice.dropped')
  return (
    <div className="absolute bottom-s4 right-s4 z-30 flex max-w-sm items-start gap-s1 shadow-float">
      <Alert className="min-w-0">{text}</Alert>
      <button
        type="button"
        aria-label={t('graph.notice.close')}
        onClick={dismiss}
        className="inline-flex size-8 shrink-0 items-center justify-center rounded-md bg-panel hover:bg-panel-2"
      >
        <X size={16} strokeWidth={1.75} aria-hidden />
      </button>
    </div>
  )
}
