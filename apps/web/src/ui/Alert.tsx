import type { ReactNode } from 'react'
import { AlertCircle, CheckCircle2, Info, TriangleAlert } from 'lucide-react'
import { cn } from './cn'

interface Props {
  kind?: 'error' | 'ok' | 'info' | 'warn'
  children: ReactNode
  className?: string
}

const styles = {
  error: { cls: 'border-err text-err', Icon: AlertCircle },
  ok: { cls: 'border-ok text-ok', Icon: CheckCircle2 },
  info: { cls: 'border-info text-info', Icon: Info },
  warn: { cls: 'border-warn text-warn', Icon: TriangleAlert },
}

/** Mensaje de estado: siempre icono + texto, y región aria-live. */
export function Alert({ kind = 'error', children, className }: Props) {
  const { cls, Icon } = styles[kind]
  return (
    <div
      role={kind === 'error' ? 'alert' : 'status'}
      aria-live={kind === 'error' ? 'assertive' : 'polite'}
      className={cn('flex items-start gap-s2 rounded-md border bg-panel px-s3 py-s2 text-14', cls, className)}
    >
      <Icon size={16} strokeWidth={1.75} className="mt-0.5 shrink-0" aria-hidden />
      <div className="min-w-0 break-words">{children}</div>
    </div>
  )
}
