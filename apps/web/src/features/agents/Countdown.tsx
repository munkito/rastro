import './texts'
import { useTranslation } from 'react-i18next'
import { clock, secondsLeft } from './format'
import { useNow } from './useNow'

/**
 * Tiempo que queda a una solicitud pendiente. `role="timer"` no anuncia cada segundo; en el último minuto el
 * texto cambia y se pinta con `--warn`.
 */
export function Countdown({ expiresAt, now }: { expiresAt: string; now?: number }) {
  const { t } = useTranslation()
  const own = useNow(1000, now === undefined)
  const secs = secondsLeft(expiresAt, now ?? own)
  const text = secs === 0 ? t('agents.requests.time_expired') : secs < 60 ? t('agents.requests.time_last_minute') : t('agents.requests.time_left', { time: clock(secs) })
  return (
    <span role="timer" aria-live="off" className={secs < 60 ? 'font-medium text-warn' : 'text-ink-2'}>
      {text}
    </span>
  )
}
