import { lazy, Suspense } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { LogOut, Moon, Sun } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { NavLink, useNavigate } from 'react-router-dom'
import { logout } from '@/features/auth/api'
import { AgentRequestsNavLink } from '@/features/agents/AgentRequestsNavLink'
import { canSeeAudit, canSeeUsers, ME_KEY, useMe } from '@/features/auth/useAuth'
import { LOCALES, setLocale } from '@/i18n'
import type { Locale } from '@/i18n'
import { cn } from '@/ui/cn'
import { useTheme } from './theme'

// la campana (sondeo de avisos y su lista) va en su propio trozo: no pesa en el bundle inicial
const NotificationsBell = lazy(() => import('@/features/notifications/NotificationsBell'))

const link = ({ isActive }: { isActive: boolean }) =>
  cn(
    'inline-flex h-full items-center whitespace-nowrap border-b-2 px-s2 text-14 hover:bg-panel-2',
    isActive ? 'border-accent text-ink' : 'border-transparent text-ink-2',
  )
const iconBtn =
  'inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-s1 rounded-md px-s2 text-14 text-ink hover:bg-panel-2 pointer-fine:h-9 pointer-fine:min-h-0 pointer-fine:min-w-9'

export function TopBar() {
  const { t, i18n } = useTranslation()
  const me = useMe().data
  const nav = useNavigate()
  const qc = useQueryClient()
  const { theme, toggle } = useTheme()
  const out = useMutation({
    mutationFn: logout,
    onSettled: () => {
      qc.clear()
      qc.setQueryData(ME_KEY, null)
      nav('/login', { replace: true })
    },
  })
  const lang = (i18n.language === 'en' ? 'en' : 'es') as Locale

  return (
    <header className="sticky top-0 z-40 flex min-h-11 flex-wrap items-center gap-x-s2 border-b border-line bg-panel px-s3 sm:h-11 sm:flex-nowrap">
      <span className="mr-s2 flex-1 font-semibold sm:flex-none">{t('app.name')}</span>
      <nav aria-label={t('nav.main')} className="order-last flex h-11 w-full min-w-0 items-stretch overflow-x-auto sm:order-none sm:h-full sm:w-auto sm:flex-1">
        <NavLink to="/cases" className={link}>
          {t('nav.cases')}
        </NavLink>
        <NavLink to="/search" className={link}>
          {t('nav.search')}
        </NavLink>
        <NavLink to="/machines" className={link}>
          {t('machines.nav')}
        </NavLink>
        {canSeeUsers(me?.role) && (
          <NavLink to="/users" className={link}>
            {t('nav.users')}
          </NavLink>
        )}
        {canSeeUsers(me?.role) && (
          <NavLink to="/admin/transforms" className={link}>
            {t('admin.transforms.nav')}
          </NavLink>
        )}
        {canSeeUsers(me?.role) && (
          <NavLink to="/admin/extensions" className={link}>
            {t('remote.nav')}
          </NavLink>
        )}
        {canSeeUsers(me?.role) && (
          <NavLink to="/admin/datasets" className={link}>
            {t('datasets.nav')}
          </NavLink>
        )}
        {canSeeUsers(me?.role) && (
          <NavLink to="/admin/automation" className={link}>
            {t('automation.nav')}
          </NavLink>
        )}
        {canSeeAudit(me?.role) && (
          <NavLink to="/audit" className={link}>
            {t('nav.audit')}
          </NavLink>
        )}
        <AgentRequestsNavLink />
        <NavLink to="/account" className={link}>
          {t('nav.account')}
        </NavLink>
      </nav>
      <Suspense fallback={null}>
        <NotificationsBell />
      </Suspense>
      <label className="sr-only" htmlFor="lang-select">
        {t('nav.language')}
      </label>
      <select
        id="lang-select"
        value={lang}
        onChange={(e) => setLocale(e.target.value as Locale)}
        className="min-h-[44px] rounded-sm border border-line-strong bg-panel px-s1 text-13 pointer-fine:h-8 pointer-fine:min-h-0"
      >
        {LOCALES.map((l) => (
          <option key={l} value={l}>
            {l.toUpperCase()}
          </option>
        ))}
      </select>
      <button type="button" className={iconBtn} onClick={toggle} aria-label={theme === 'dark' ? t('nav.theme_light') : t('nav.theme_dark')}>
        {theme === 'dark' ? <Sun size={20} strokeWidth={1.75} aria-hidden /> : <Moon size={20} strokeWidth={1.75} aria-hidden />}
      </button>
      <button type="button" className={iconBtn} onClick={() => out.mutate()}>
        <LogOut size={20} strokeWidth={1.75} aria-hidden />
        <span className="hidden sm:inline">{t('nav.logout')}</span>
        <span className="sr-only sm:hidden">{t('nav.logout')}</span>
      </button>
    </header>
  )
}
