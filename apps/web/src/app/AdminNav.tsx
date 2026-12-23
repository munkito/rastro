import { ChevronDown } from 'lucide-react'
import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { NavLink, useLocation } from 'react-router-dom'
import { cn } from '@/ui/cn'

/** Las páginas de administración, agrupadas tras un botón para que la barra quepa (F6b-2: a 1360 px se cortaba). */
const ADMIN_LINKS = [
  { to: '/users', key: 'nav.users' },
  { to: '/admin/transforms', key: 'admin.transforms.nav' },
  { to: '/admin/extensions', key: 'remote.nav' },
  { to: '/admin/datasets', key: 'datasets.nav' },
  { to: '/admin/automation', key: 'automation.nav' },
] as const

const item = ({ isActive }: { isActive: boolean }) =>
  cn(
    'flex min-h-[44px] items-center rounded-sm px-s3 text-14 outline-none hover:bg-panel-2 focus-visible:bg-panel-2 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent pointer-fine:min-h-8',
    isActive ? 'font-medium text-ink' : 'text-ink-2',
  )

/**
 * Botón de navegación que despliega los enlaces de administración (patrón «disclosure» de WAI-ARIA, no un menú:
 * dentro siguen siendo enlaces). Escape cierra y devuelve el foco; un clic fuera o navegar también cierran.
 */
export function AdminNav() {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const id = useId()
  const button = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const { pathname } = useLocation()
  const active = ADMIN_LINKS.some((l) => pathname === l.to || pathname.startsWith(`${l.to}/`))

  const [style, setStyle] = useState<CSSProperties>({})

  useEffect(() => setOpen(false), [pathname])
  // la barra se desplaza en horizontal (overflow): el panel va `fixed`, colocado bajo el botón
  useLayoutEffect(() => {
    if (!open || !button.current) return
    const r = button.current.getBoundingClientRect()
    setStyle({ top: r.bottom + 4, left: Math.max(8, Math.min(r.left, window.innerWidth - 232)) })
  }, [open])
  useEffect(() => {
    if (!open) return
    const onDown = (e: PointerEvent) => {
      const target = e.target as Node
      if (!panel.current?.contains(target) && !button.current?.contains(target)) setOpen(false)
    }
    const onResize = () => setOpen(false)
    document.addEventListener('pointerdown', onDown)
    window.addEventListener('resize', onResize)
    return () => {
      document.removeEventListener('pointerdown', onDown)
      window.removeEventListener('resize', onResize)
    }
  }, [open])

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key !== 'Escape' || !open) return
    e.preventDefault()
    setOpen(false)
    button.current?.focus()
  }

  return (
    <div className="relative flex h-full items-stretch" onKeyDown={onKeyDown}>
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen((o) => !o)}
        className={cn(
          'inline-flex h-full items-center gap-s1 whitespace-nowrap border-b-2 px-s2 text-14 hover:bg-panel-2 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-accent',
          active ? 'border-accent text-ink' : 'border-transparent text-ink-2',
        )}
      >
        {t('nav.admin')}
        <ChevronDown size={16} strokeWidth={1.75} aria-hidden className={cn('transition-transform motion-reduce:transition-none', open && 'rotate-180')} />
      </button>
      <div ref={panel} id={id} hidden={!open} style={style} className="fixed z-50 w-56 rounded-md border border-line bg-panel p-s1 shadow-float">
        <ul>
          {ADMIN_LINKS.map((l) => (
            <li key={l.to}>
              <NavLink to={l.to} className={item}>
                {t(l.key)}
              </NavLink>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
