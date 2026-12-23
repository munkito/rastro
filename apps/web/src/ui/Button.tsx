import type { ButtonHTMLAttributes, Ref } from 'react'
import { Loader2 } from 'lucide-react'
import { cn } from './cn'

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger'

interface Props extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant
  loading?: boolean
  size?: 'md' | 'lg'
  ref?: Ref<HTMLButtonElement>
}

const variants: Record<Variant, string> = {
  primary: 'bg-accent text-accent-ink hover:brightness-110 active:brightness-95',
  secondary: 'border border-line-strong bg-panel text-ink hover:bg-panel-2 active:bg-line',
  ghost: 'text-ink hover:bg-panel-2 active:bg-line',
  danger: 'bg-err text-accent-ink hover:brightness-110 active:brightness-95',
}

export function Button({
  variant = 'secondary',
  loading = false,
  size = 'md',
  className,
  disabled,
  children,
  type = 'button',
  ...rest
}: Props) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={cn(
        'inline-flex items-center justify-center gap-s2 rounded-md px-s3 text-14 font-medium',
        'min-h-[44px] pointer-fine:min-h-0',
        size === 'lg' ? 'pointer-fine:h-10' : 'pointer-fine:h-8',
        'disabled:cursor-not-allowed disabled:opacity-50',
        // aria-disabled (bloqueado sin perder el foco) se ve igual que disabled y no se ilumina al pasar el ratón
        'aria-disabled:cursor-not-allowed aria-disabled:opacity-50 aria-disabled:hover:brightness-100 aria-disabled:active:brightness-100',
        variants[variant],
        className,
      )}
      {...rest}
    >
      {loading && <Loader2 size={16} strokeWidth={1.75} className="motion-safe:animate-spin" aria-hidden />}
      {children}
    </button>
  )
}
