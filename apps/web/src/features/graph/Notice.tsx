import { useEffect, type ReactNode } from 'react'
import type { TFunction } from 'i18next'
import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { skippedSummary } from './counts'
import { useGraphStore } from './store'
import type { StoreNotice } from './store'

const AUTO_CLOSE_MS = 6000
/** Errores de la API con texto propio (F1.md §3). */
const KNOWN_REASONS = ['self_link', 'duplicate_link', 'duplicate_tmp_id', 'duplicate_op_id']

type Pasted = Extract<StoreNotice, { code: 'pasted' }>

/** «Pegado: 3 entidades nuevas. 1 se fundió con una existente. 2 descartadas, 1 repetida.» */
function pastedText(t: TFunction, n: Pasted): string {
  const skipped = skippedSummary(t, n.ignored, n.duplicates)
  return [
    t('graph.notice.pasted', { count: n.created }),
    n.merged > 0 && t('graph.notice.pasted_merged', { count: n.merged }),
    skipped && `${skipped.charAt(0).toUpperCase()}${skipped.slice(1)}.`,
  ]
    .filter(Boolean)
    .join(' ')
}

/** Contenedor fijo abajo a la derecha; región viva siempre montada: solo cambia su contenido. */
function ToastShell({ children }: { children?: ReactNode }) {
  return (
    <div aria-live="polite" className="absolute bottom-s4 right-s4 z-30">
      {children}
    </div>
  )
}

/**
 * Aviso de lo que se descartó, rechazó o hizo (pegar, fijar). Los errores no se cierran solos
 * (DESIGN_SYSTEM §7); los informativos sí, a los 6 s.
 */
export function NoticeToast() {
  const { t } = useTranslation()
  const n = useGraphStore((s) => s.notice)
  const dismiss = useGraphStore((s) => s.dismissNotice)
  const info = n?.code === 'pasted' || n?.code === 'pinned' || n?.code === 'entity_missing' || n?.code === 'collection_opened'
  useEffect(() => {
    if (!n || !info) return
    const h = setTimeout(dismiss, AUTO_CLOSE_MS)
    return () => clearTimeout(h)
  }, [n, info, dismiss])
  const pasting = useGraphStore((s) => s.pasting)
  if (!n) {
    return (
      <ToastShell>
        {pasting && (
          <div className="max-w-sm shadow-float">
            <Alert kind="info">{t('graph.paste.working')}</Alert>
          </div>
        )}
      </ToastShell>
    )
  }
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
            ? [n.created || n.merged ? pastedText(t, n) : t('graph.notice.pasted_none'), n.degraded && t('graph.notice.detect_skipped')]
                .filter(Boolean)
                .join(' ')
            : n.code === 'pinned'
              ? t('graph.notice.pinned')
              : n.code === 'entity_missing'
                ? t('graph.notice.entity_missing')
                : n.code === 'collection_opened'
                  ? t('graph.notice.collection_opened', { count: n.count })
                : t('graph.notice.dropped')
  return (
    <ToastShell>
      <div className="flex max-w-sm items-start gap-s1 shadow-float">
        <Alert kind={n.code === 'pasted' && n.created + n.merged > 0 ? 'ok' : info ? 'info' : 'error'} className="min-w-0">
          {text}
        </Alert>
        <button
          type="button"
          aria-label={t('graph.notice.close')}
          onClick={dismiss}
          className="inline-flex size-11 shrink-0 items-center justify-center rounded-md bg-panel hover:bg-panel-2 pointer-fine:size-8"
        >
          <X size={16} strokeWidth={1.75} aria-hidden />
        </button>
      </div>
    </ToastShell>
  )
}
