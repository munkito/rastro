import './texts'
import '@/features/machines/texts'
import { useEffect, useId, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bell, Bot, Check, CalendarClock, CircleAlert, MessageCircleQuestion, TriangleAlert, Zap } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { listMachines } from '@/features/machines/api'
import { cn } from '@/ui/cn'
import { listNotifications, markAllRead, markRead, NOTIFICATIONS_KEY, POLL_MS } from './api'
import type { AppNotification, NotificationList } from './api'
import { notificationAction, notificationLink, notificationText, relativeTime } from './describe'

const ICONS: Record<string, LucideIcon> = {
  schedule_diff: CalendarClock,
  schedule_skipped: CalendarClock,
  schedule_stopped: CalendarClock,
  prompt_pending: MessageCircleQuestion,
  trigger_throttled: Zap,
  trigger_disabled: Zap,
  trigger_skipped: Zap,
  machine_failed: CircleAlert,
  // piden revisar algo: el mismo aviso que una pregunta pendiente, no el icono de su objeto
  schedule_machine_changed: TriangleAlert,
  trigger_machine_changed: TriangleAlert,
  agent_request: Bot,
}
const iconBtn =
  'relative inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-s1 rounded-md px-s2 text-14 text-ink hover:bg-panel-2 pointer-fine:h-9 pointer-fine:min-h-0 pointer-fine:min-w-9'

/**
 * Campana de avisos de la barra superior (F5-20, DESIGN_SYSTEM §17.2): sondea cada 60 s, cuenta los no leídos y
 * abre una lista donde se marca uno o todos como leídos. Los avisos solo llevan ids y recuentos.
 */
export default function NotificationsBell() {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const id = useId()
  const root = useRef<HTMLDivElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const q = useQuery({ queryKey: NOTIFICATIONS_KEY, queryFn: () => listNotifications(), refetchInterval: POLL_MS, retry: 1 })
  // los nombres de las machines salen de la lista que ya tiene la caché; si no está, el aviso dice «una machine»
  const machines = useQuery({ queryKey: ['machines'], queryFn: listMachines, enabled: open, staleTime: 60_000 })
  const names = new Map((Array.isArray(machines.data) ? machines.data : []).map((m) => [m.ref, i18n.language === 'en' && m.display_name_en ? m.display_name_en : m.display_name]))
  const nameOf = (ref: string | undefined) => (ref ? (names.get(ref) ?? ref) : t('notifications.a_machine'))
  const items = Array.isArray(q.data?.items) ? q.data!.items : []
  const unread = typeof q.data?.unread === 'number' ? q.data.unread : 0
  // anuncia los avisos que llegan después de la primera carga (no el recuento inicial)
  const seen = useRef<number | null>(null)
  const [announce, setAnnounce] = useState('')
  useEffect(() => {
    if (!q.isSuccess) return
    if (seen.current !== null && unread > seen.current) setAnnounce(t('notifications.new_notifications', { count: unread - seen.current }))
    seen.current = unread
  }, [q.isSuccess, unread, t])

  const mark = (apply: (l: NotificationList) => NotificationList) => qc.setQueryData<NotificationList>(NOTIFICATIONS_KEY, (old) => (old ? apply(old) : old))
  const one = useMutation({
    mutationFn: markRead,
    onSuccess: (_d, nid) => {
      mark((l) => ({ items: l.items.map((n) => (n.id === nid && !n.read_at ? { ...n, read_at: new Date().toISOString() } : n)), unread: Math.max(0, l.unread - (l.items.find((n) => n.id === nid && !n.read_at) ? 1 : 0)) }))
      void qc.invalidateQueries({ queryKey: NOTIFICATIONS_KEY })
    },
  })
  const all = useMutation({
    mutationFn: markAllRead,
    onSuccess: () => {
      mark((l) => ({ items: l.items.map((n) => ({ ...n, read_at: n.read_at ?? new Date().toISOString() })), unread: 0 }))
      void qc.invalidateQueries({ queryKey: NOTIFICATIONS_KEY })
    },
  })

  useEffect(() => {
    if (!open) return
    panel.current?.focus()
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false)
    }
    const escape = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      e.stopPropagation()
      setOpen(false)
      button.current?.focus()
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [open])

  const label = unread > 0 ? t('notifications.bell_unread', { count: unread }) : t('notifications.bell')
  return (
    <div
      ref={root}
      className="relative inline-flex"
      onBlur={(e) => {
        // al sacar el foco de la campana y de su lista (Tab hacia fuera), la lista se cierra
        if (open && e.relatedTarget instanceof Node && !root.current?.contains(e.relatedTarget)) setOpen(false)
      }}
    >
      <span role="status" className="sr-only">
        {announce}
      </span>
      <button ref={button} type="button" className={iconBtn} aria-label={label} aria-haspopup="dialog" aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setOpen(!open)}>
        <Bell size={20} strokeWidth={1.75} aria-hidden />
        {unread > 0 && (
          <span aria-hidden className="absolute right-0.5 top-0.5 min-w-4 rounded-full bg-accent px-1 text-center text-12 font-semibold leading-4 text-accent-ink">
            {unread > 99 ? '99+' : unread}
          </span>
        )}
      </button>
      {open && (
        <div
          ref={panel}
          id={id}
          role="dialog"
          tabIndex={-1}
          aria-label={t('notifications.title')}
          className="fixed inset-x-s2 top-12 z-50 flex max-h-[min(30rem,calc(100dvh-4rem))] flex-col rounded-md border border-line bg-panel text-14 shadow-float outline-none sm:absolute sm:inset-x-auto sm:right-0 sm:top-full sm:mt-s1 sm:w-[22.5rem]"
        >
          <div className="flex items-center justify-between gap-s2 border-b border-line px-s3 py-s2">
            <h2 className="text-14 font-semibold">{t('notifications.title')}</h2>
            <button
              type="button"
              disabled={unread === 0 || all.isPending}
              onClick={() => all.mutate()}
              className="inline-flex min-h-[44px] items-center rounded-md px-s2 text-13 text-ink underline hover:bg-panel-2 disabled:cursor-not-allowed disabled:opacity-50 pointer-fine:min-h-8"
            >
              {t('notifications.read_all')}
            </button>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {q.isError && <p role="alert" className="p-s3 text-err">{t('notifications.load_error')}</p>}
            {!q.isError && items.length === 0 && <p className="p-s3 text-ink-2">{q.isLoading ? t('common.loading') : t('notifications.empty')}</p>}
            <ul className="divide-y divide-line">
              {items.map((n) => (
                <Row key={n.id} n={n} text={notificationText(t, n, nameOf)} when={relativeTime(n.created_at, i18n.language)} onRead={() => one.mutate(n.id)} onOpen={() => (n.read_at ? undefined : one.mutate(n.id), setOpen(false))} />
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  )
}

function Row({ n, text, when, onRead, onOpen }: { n: AppNotification; text: string; when: string; onRead: () => void; onOpen: () => void }) {
  const { t } = useTranslation()
  const Icon = ICONS[n.kind] ?? TriangleAlert
  const link = notificationLink(n)
  const unread = !n.read_at
  return (
    <li className={cn('flex items-start gap-s2 px-s3 py-s2', unread && 'bg-panel-2')}>
      <span aria-hidden className={cn('mt-[7px] h-2 w-2 shrink-0 rounded-full', unread && 'bg-accent')} />
      <Icon size={16} strokeWidth={1.75} aria-hidden className="mt-0.5 shrink-0 text-ink-2" />
      <div className="min-w-0 flex-1">
        <p className={cn('break-words', unread && 'font-medium')}>
          {unread && <span className="sr-only">{t('notifications.unread')}: </span>}
          {text}
        </p>
        <p className="mt-s1 flex flex-wrap items-center gap-x-s3 text-13 text-ink-2">
          <time dateTime={n.created_at}>{when}</time>
          {link && (
            <Link to={link} onClick={onOpen} className="inline-flex min-h-[44px] items-center text-ink underline pointer-fine:min-h-6">
              {t(`notifications.${notificationAction(n)}`)}
            </Link>
          )}
        </p>
      </div>
      {unread && (
        <button type="button" aria-label={t('notifications.mark_read', { text })} title={t('notifications.mark_read_short')} onClick={onRead} className="inline-flex min-h-[44px] min-w-[44px] shrink-0 items-center justify-center rounded-md text-ink-2 hover:bg-panel pointer-fine:h-8 pointer-fine:min-h-0 pointer-fine:min-w-8">
          <Check size={16} strokeWidth={1.75} aria-hidden />
        </button>
      )}
    </li>
  )
}
