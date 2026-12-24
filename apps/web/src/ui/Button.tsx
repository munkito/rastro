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
  secondary:
    'border border-line-strong bg-panel text-ink hover:bg-panel-2 active:bg-line aria-disabled:hover:bg-panel aria-disabled:active:bg-panel',
  ghost:
    'text-ink hover:bg-panel-2 active:bg-line aria-disabled:hover:bg-transparent aria-disabled:active:bg-transparent',
  danger: 'bg-err text-accent-ink hover:brightness-110 active:brightness-95',
}

/** Clases de un botón; también para un enlace con aspecto de botón (p. ej. una descarga `<a download>`). */
export function buttonClass(variant: Variant = 'secondary', size: 'md' | 'lg' = 'md', className?: string) {
  return cn(
    'inline-flex items-center justify-center gap-s2 rounded-md px-s3 text-14 font-medium',
    'min-h-[44px] pointer-fine:min-h-0',
    size === 'lg' ? 'pointer-fine:h-10' : 'pointer-fine:h-8',
    'disabled:cursor-not-allowed disabled:opacity-50',
    // aria-disabled (bloqueado sin perder el foco) se ve igual que disabled y no se ilumina al pasar el ratón
    'aria-disabled:cursor-not-allowed aria-disabled:opacity-50 aria-disabled:hover:brightness-100 aria-disabled:active:brightness-100',
    variants[variant],
    className,
  )
}

export function Button({
  variant = 'secondary',
  loading = false,
  size = 'md',
  className,
  disabled,
  children,
  type = 'button',
  onClick,
  ...rest
}: Props) {
  const blocked = rest['aria-disabled'] === true || rest['aria-disabled'] === 'true'
  return (
    <button
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={buttonClass(variant, size, className)}
      {...rest}
      // bloqueado: ni el clic ni Intro/Espacio (que llegan como clic) lanzan la acción
      onClick={blocked ? (e) => e.preventDefault() : onClick}
    >
      {loading && <Loader2 size={16} strokeWidth={1.75} className="motion-safe:animate-spin" aria-hidden />}
      {children}
    </button>
  )
}
