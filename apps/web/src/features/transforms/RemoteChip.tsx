import { Server } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { cn } from '@/ui/cn'

/** Marca de origen «remoto» (DESIGN_SYSTEM §16): icono `Server` + texto; el nombre accesible nombra el servidor. */
export function RemoteChip({ server, className }: { server: string | null | undefined; className?: string }) {
  const { t } = useTranslation()
  const label = t('transforms.remote_label', { server: server ?? '?' })
  return (
    <span className={cn('inline-flex shrink-0 items-center gap-s1 rounded-sm border border-line px-s1 text-12 text-ink-2', className)} title={label}>
      <Server size={14} strokeWidth={1.75} aria-hidden />
      <span aria-hidden>{t('transforms.remote_chip')}</span>
      <span className="sr-only">{label}</span>
    </span>
  )
}
