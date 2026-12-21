import '@/features/machines/automationTexts'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { WarnNote } from '@/features/machines/WarnNote'
import { ApiError } from '@/lib/api'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { TextInput } from '@/ui/Field'
import { Panel } from '@/ui/Page'
import { Switch } from '../Switch'
import { getSettings, MAX_PER_HOUR, putSettings, SETTINGS_KEY } from './api'
import type { MachineSettings } from './api'

/** Pestaña «Límites»: interruptores globales de triggers y programaciones y el tope de entradas por grafo y hora. */
export function LimitsPanel() {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: SETTINGS_KEY, queryFn: getSettings })
  return (
    <Panel title={t('automation.limits.title')}>
      {q.isLoading && <p role="status" className="text-14 text-ink-2">{t('common.loading')}</p>}
      {q.isError && (
        <Alert>
          <p>{t('automation.limits.load_error')}</p>
          <Button variant="secondary" className="mt-s2" onClick={() => void q.refetch()}>
            {t('automation.retry')}
          </Button>
        </Alert>
      )}
      {q.data && <Form s={q.data} />}
    </Panel>
  )
}

function Form({ s }: { s: MachineSettings }) {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const [triggers, setTriggers] = useState(s.triggers_enabled)
  const [schedules, setSchedules] = useState(s.schedules_enabled)
  const [hour, setHour] = useState(s.triggers_per_graph_hour === null ? '' : String(s.triggers_per_graph_hour))
  const [shown, setShown] = useState(false)
  const [saved, setSaved] = useState(false)
  const save = useMutation({
    mutationFn: putSettings,
    onSuccess: (data) => {
      setSaved(true)
      qc.setQueryData(SETTINGS_KEY, data)
    },
  })
  const n = hour.trim() === '' ? null : Number(hour)
  const bad = n !== null && (!Number.isInteger(n) || n < 1 || n > MAX_PER_HOUR)
  const nf = (v: number) => v.toLocaleString(i18n.language)
  const when = s.updated_at ? new Date(s.updated_at).toLocaleString(i18n.language) : null
  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        setShown(true)
        setSaved(false)
        if (bad) return
        save.mutate({ triggers_enabled: triggers, schedules_enabled: schedules, triggers_per_graph_hour: n })
      }}
      className="flex max-w-xl flex-col gap-s4 text-14"
    >
      <p className="text-ink-2">{t('automation.limits.intro')}</p>
      <div>
        <Switch label={t('automation.limits.triggers')} showState checked={triggers} onChange={(v) => (setSaved(false), setTriggers(v))} />
        <p className="text-13 text-ink-2">{t('automation.limits.triggers_hint')}</p>
        {!s.env.triggers && <div className="mt-s2"><WarnNote>{t('automation.limits.env_off')}</WarnNote></div>}
      </div>
      <div>
        <Switch label={t('automation.limits.schedules')} showState checked={schedules} onChange={(v) => (setSaved(false), setSchedules(v))} />
        <p className="text-13 text-ink-2">{t('automation.limits.schedules_hint')}</p>
        {!s.env.schedules && <div className="mt-s2"><WarnNote>{t('automation.limits.env_off')}</WarnNote></div>}
      </div>
      <TextInput
        label={t('automation.limits.per_hour')}
        hint={t('automation.limits.per_hour_hint', { env: nf(s.env.triggers_per_graph_hour), max: nf(MAX_PER_HOUR) })}
        error={shown && bad ? t('automation.limits.per_hour_range', { max: nf(MAX_PER_HOUR) }) : undefined}
        value={hour}
        onChange={(e) => (setSaved(false), setHour(e.target.value))}
        inputMode="numeric"
        className="max-w-40 font-mono"
        placeholder={String(s.env.triggers_per_graph_hour)}
      />
      <p className="text-13 text-ink-2">
        {t('automation.limits.effective', {
          triggers: t(s.effective.triggers ? 'automation.limits.triggers_on' : 'automation.limits.triggers_off'),
          schedules: t(s.effective.schedules ? 'automation.limits.schedules_on' : 'automation.limits.schedules_off'),
          count: nf(s.effective.triggers_per_graph_hour),
          env: nf(s.env.triggers_per_graph_hour),
        })}
        {when && s.updated_by ? ` ${t('automation.limits.updated', { who: s.updated_by, when })}` : ''}
      </p>
      {save.error ? <Alert>{t(`automation.errors.${save.error instanceof ApiError ? save.error.code : 'unknown'}`, { defaultValue: t('automation.errors.unknown') })}</Alert> : null}
      {saved && <Alert kind="ok">{t('automation.limits.saved')}</Alert>}
      <div>
        <Button type="submit" variant="primary" loading={save.isPending}>
          {t('automation.limits.save')}
        </Button>
      </div>
    </form>
  )
}
