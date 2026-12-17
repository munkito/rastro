import { useEffect } from 'react'
import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { useGraphStore } from './store'

const AUTO_CLOSE_MS = 6000
/** Errores de la API con texto propio (F1.md §3). */
const KNOWN_REASONS = ['self_link', 'duplicate_link', 'duplicate_tmp_id', 'duplicate_op_id']

/**
 * Aviso de lo que se descartó, rechazó o hizo (pegar, fijar). Los errores no se cierran solos
 * (DESIGN_SYSTEM §7); los informativos sí, a los 6 s.
 */
export function NoticeToast() {
  const { t } = useTranslation()
  const n = useGraphStore((s) => s.notice)
  const dismiss = useGraphStore((s) => s.dismissNotice)
  const info = n?.code === 'pasted' || n?.code === 'pinned'
  useEffect(() => {
    if (!n || !info) return
    const h = setTimeout(dismiss, AUTO_CLOSE_MS)
    return () => clearTimeout(h)
  }, [n, info, dismiss])
  if (!n) return null
  const text =
    n.code === 'rejected'
      ? n.reason && KNOWN_REASONS.includes(n.reason)
        ? t(`graph.notice.reason.${n.reason}`)
        : t('graph.notice.rejected', { message: n.message })
      : n.code === 'fatal'
        ? t('graph.notice.fatal', { detail: n.detail })
        : n.code === 'undo_failed'
          ? t('graph.notice.undo_failed')
          : n.code === 'pasted'
            ? n.created
              ? t('graph.notice.pasted', { count: n.created, ignored: n.ignored, duplicates: n.duplicates })
              : t('graph.notice.pasted_none')
            : n.code === 'pinned'
              ? t('graph.notice.pinned')
              : t('graph.notice.dropped')
  return (
    <div className="absolute bottom-s4 right-s4 z-30 flex max-w-sm items-start gap-s1 shadow-float">
      <Alert kind={n.code === 'pasted' && n.created ? 'ok' : info ? 'info' : 'error'} className="min-w-0">
        {text}
      </Alert>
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
