import './automationTexts'
import { useEffect, useId, useMemo, useState } from 'react'
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { Field } from '@/ui/Field'
import { cn } from '@/ui/cn'
import { CronError, cronProblem, isValidTimeZone, nextFires, parseCron } from './cron'
import { describeCron } from './cronText'

const PRESETS = [
  { id: 'daily', cron: '0 7 * * *' },
  { id: 'weekly', cron: '0 7 * * 1' },
  { id: 'hourly', cron: '0 * * * *' },
] as const

/** Silencio (ms) tras la última pulsación antes de anunciar la vista previa. */
const ANNOUNCE_MS = 800

const control = 'w-full rounded-sm border bg-panel px-s2 text-14 text-ink placeholder:text-ink-2 min-h-[44px] pointer-fine:h-8 pointer-fine:min-h-0'

/** Texto del motivo de un cron no válido, en llano. */
export function cronErrorText(t: TFunction, e: CronError): string {
  return t(`automation.cron.err.${e.code}`, { field: e.field ? t(`automation.cron.field.${e.field}`) : '' })
}

let zones: string[] | null = null
function allZones(): string[] {
  if (!zones) {
    const f = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf
    zones = typeof f === 'function' ? f('timeZone') : []
  }
  return zones
}

/**
 * Campo de cron con ayuda en llano y las 3 próximas ejecuciones en la zona elegida (DESIGN_SYSTEM §17.2). El cálculo
 * es local (`cron.ts`): es una vista previa, y la programación guardada trae las del servidor.
 */
export function CronField({ cron, tz, onCron, onTz, serverError }: { cron: string; tz: string; onCron: (v: string) => void; onTz: (v: string) => void; serverError?: string | undefined }) {
  const { t, i18n } = useTranslation()
  const base = useId()
  const problem = useMemo(() => cronProblem(cron), [cron])
  const tzOk = isValidTimeZone(tz)
  const view = useMemo(() => {
    if (problem || !tzOk) return null
    const when = describeCron(t, parseCron(cron), i18n.language)
    const fmt = new Intl.DateTimeFormat(i18n.language, { timeZone: tz, weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })
    return { when, runs: nextFires(cron, tz, new Date(), 3).map((d) => ({ iso: d.toISOString(), text: fmt.format(d) })) }
  }, [cron, tz, problem, tzOk, t, i18n.language])
  // la región viva solo anuncia cuando se deja de teclear (≈ 800 ms) o al salir del campo, no en cada pulsación
  const spoken = view ? `${view.when}. ${t('automation.cron.next')} ${view.runs.map((r) => r.text).join('; ')}` : ''
  const [announced, setAnnounced] = useState(spoken)
  useEffect(() => {
    if (spoken === announced) return
    const id = setTimeout(() => setAnnounced(spoken), ANNOUNCE_MS)
    return () => clearTimeout(id)
  }, [spoken, announced])
  const cronErr = cron.trim() === '' ? t('automation.cron.err.empty') : problem ? cronErrorText(t, problem) : serverError
  return (
    <div className="flex flex-col gap-s3">
      <Field label={t('automation.cron.label')} error={cronErr} hint={t('automation.cron.hint')}>
        {({ id, describedBy, invalid }) => (
          <input
            id={id}
            value={cron}
            onChange={(e) => onCron(e.target.value)}
            onBlur={() => setAnnounced(spoken)}
            spellCheck={false}
            autoComplete="off"
            aria-describedby={[describedBy, `${base}-help`].filter(Boolean).join(' ')}
            aria-invalid={invalid || undefined}
            className={cn(control, 'font-mono', invalid ? 'border-err' : 'border-line-strong')}
          />
        )}
      </Field>
      <div role="group" aria-label={t('automation.cron.presets')} className="flex flex-wrap gap-s1">
        {PRESETS.map((p) => (
          <button
            key={p.id}
            type="button"
            onClick={() => onCron(p.cron)}
            className="inline-flex min-h-[44px] items-center rounded-sm border border-line-strong px-s2 text-13 hover:bg-panel-2 pointer-fine:min-h-7"
          >
            {t(`automation.cron.preset_${p.id}`)}
          </button>
        ))}
      </div>
      <Field label={t('automation.cron.tz')} error={tzOk ? undefined : t('automation.cron.err.cron_timezone')} hint={t('automation.cron.tz_hint')}>
        {({ id, describedBy, invalid }) => (
          <>
            <input
              id={id}
              value={tz}
              onChange={(e) => onTz(e.target.value)}
              list={`${base}-zones`}
              spellCheck={false}
              autoComplete="off"
              aria-describedby={describedBy}
              aria-invalid={invalid || undefined}
              className={cn(control, invalid ? 'border-err' : 'border-line-strong')}
            />
            <datalist id={`${base}-zones`}>
              {allZones().map((z) => (
                <option key={z} value={z} />
              ))}
            </datalist>
          </>
        )}
      </Field>
      <p aria-live="polite" className="sr-only">
        {announced}
      </p>
      <div id={`${base}-help`} className="text-13">
        {view && (
          <>
            <p className="font-medium">{view.when}</p>
            <p className="mt-s1 text-ink-2">{t('automation.cron.next')}</p>
            <ol className="list-decimal pl-s5 text-ink-2">
              {view.runs.map((r) => (
                <li key={r.iso}>
                  <time dateTime={r.iso}>{r.text}</time>
                </li>
              ))}
            </ol>
          </>
        )}
      </div>
    </div>
  )
}
