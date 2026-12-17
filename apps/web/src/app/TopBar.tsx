import { useMutation, useQueryClient } from '@tanstack/react-query'
import { LogOut, Moon, Sun } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { NavLink, useNavigate } from 'react-router-dom'
import { logout } from '@/features/auth/api'
import { canSeeAudit, canSeeUsers, ME_KEY, useMe } from '@/features/auth/useAuth'
import { LOCALES, setLocale } from '@/i18n'
import type { Locale } from '@/i18n'
import { cn } from '@/ui/cn'
import { useTheme } from './theme'

const link = ({ isActive }: { isActive: boolean }) =>
  cn(
    'inline-flex h-full items-center whitespace-nowrap border-b-2 px-s2 text-14 hover:bg-panel-2',
    isActive ? 'border-accent text-ink' : 'border-transparent text-ink-2',
  )
const iconBtn = 'inline-flex h-9 min-w-9 items-center justify-center gap-s1 rounded-md px-s2 text-14 hover:bg-panel-2 text-ink'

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
    <header className="sticky top-0 z-40 flex h-11 items-center gap-s2 border-b border-line bg-panel px-s3">
      <span className="mr-s2 font-semibold">{t('app.name')}</span>
      <nav aria-label={t('nav.main')} className="flex h-full min-w-0 flex-1 items-stretch overflow-x-auto">
        <NavLink to="/cases" className={link}>
          {t('nav.cases')}
        </NavLink>
        {canSeeUsers(me?.role) && (
          <NavLink to="/users" className={link}>
            {t('nav.users')}
          </NavLink>
        )}
        {canSeeAudit(me?.role) && (
          <NavLink to="/audit" className={link}>
            {t('nav.audit')}
          </NavLink>
        )}
        <NavLink to="/account" className={link}>
          {t('nav.account')}
        </NavLink>
      </nav>
      <label className="sr-only" htmlFor="lang-select">
        {t('nav.language')}
      </label>
      <select
        id="lang-select"
        value={lang}
        onChange={(e) => setLocale(e.target.value as Locale)}
        className="h-8 rounded-sm border border-line bg-panel px-s1 text-13"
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
