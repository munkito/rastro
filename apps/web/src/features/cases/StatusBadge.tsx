import { useTranslation } from 'react-i18next'
import { Badge } from '@/ui/Badge'
import type { CaseStatus } from '@/lib/types'

export const STATUS_COLOR: Record<CaseStatus, string> = {
  open: 'var(--ok)',
  closed: 'var(--warn)',
  archived: 'var(--ink-2)',
}

/** Chip del estado del caso: el punto lleva el color del estado y el texto lo nombra. */
export function StatusBadge({ status }: { status: CaseStatus }) {
  const { t } = useTranslation()
  return <Badge color={STATUS_COLOR[status]}>{t(`status.${status}`)}</Badge>
}
