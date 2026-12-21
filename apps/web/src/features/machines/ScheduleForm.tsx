import './automationTexts'
import './texts'
import { useId, useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useGraphStore } from '@/features/graph/store'
import { ApiError } from '@/lib/api'
import { Alert } from '@/ui/Alert'
import { WarnNote } from './WarnNote'
import { Button } from '@/ui/Button'
import { SelectInput } from '@/ui/Field'
import { getMachine, listMachines } from './api'
import { browserTimeZone, cronProblem, isValidTimeZone } from './cron'
import { CronField } from './CronField'
import { createSchedule, listWebhookChoices, schedulesKey } from './automationApi'
import { useTransformIndex } from './MachineChips'
import { machineTargets } from './MachineMenuSection'
import { machineName, MACHINES_KEY } from './MachinesPage'

const DEFAULT_CRON = '0 7 * * 1'

/** Alta de una programación (F5-18): machine, entradas (la selección actual), cron, zona, webhook y confirmaciones. */
export function ScheduleForm({ graphId, onDone, onCancel }: { graphId: string; onDone: () => void; onCancel: () => void }) {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const base = useId()
  const { nameOf } = useTransformIndex()
  const machines = useQuery({ queryKey: MACHINES_KEY, queryFn: listMachines, staleTime: 30_000 })
  const hooks = useQuery({ queryKey: ['webhook-choices'], queryFn: listWebhookChoices, retry: false, staleTime: 60_000 })
  const selection = useGraphStore((s) => s.selection)
  const [ref, setRef] = useState('')
  const [cron, setCron] = useState(DEFAULT_CRON)
  const [cronTouched, setCronTouched] = useState(false)
  const [tz, setTz] = useState(browserTimeZone)
  const [hook, setHook] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [accept, setAccept] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)
  const [need, setNeed] = useState({ confirm: false, accept: false })

  const list = (Array.isArray(machines.data) ? machines.data : []).filter((m) => typeof m?.ref === 'string' && m.available)
  const chosen = list.find((m) => m.ref === ref)
  const detail = useQuery({ queryKey: ['machine', ref], queryFn: () => getMachine(ref), enabled: Boolean(ref) })
  const model = useGraphStore.getState().engine?.model
  const targets = useMemo(
    () => (chosen ? machineTargets(chosen, selection, (id) => model?.entities.get(id)?.type_id) : []),
    [chosen, selection, model],
  )
  const confirmSteps = detail.data?.confirm_steps ?? []
  const pending = (detail.data?.disclaimers ?? []).filter((d) => !d.accepted)
  const needConfirm = confirmSteps.length > 0 || need.confirm
  const needAccept = pending.length > 0 || need.accept
  const cronOk = cronProblem(cron) === null && isValidTimeZone(tz)
  const ready = Boolean(chosen) && Boolean(detail.data) && targets.length > 0 && cronOk && (!needConfirm || confirm) && (!needAccept || accept) && !busy

  const pick = (value: string) => {
    setRef(value)
    setNeed({ confirm: false, accept: false })
    setConfirm(false)
    setAccept(false)
    // el `schedule` del YAML es solo una propuesta: se usa mientras no se haya tocado el cron
    const proposal = list.find((m) => m.ref === value)?.schedule
    if (proposal && !cronTouched && cronProblem(proposal) === null) setCron(proposal)
  }

  const submit = async () => {
    setBusy(true)
    setError(null)
    try {
      await createSchedule(graphId, {
        machine_ref: ref,
        cron: cron.trim().split(/\s+/).join(' '),
        tz,
        entity_ids: targets,
        enabled: true,
        confirm: needConfirm && confirm,
        webhook_id: hook || null,
        disclaimers_accepted: needAccept && accept,
        // la confirmación vale para la versión revisada: si cambió, la API responde 409 machine_changed
        ...(detail.data?.definition_sha256 ? { definition_sha256: detail.data.definition_sha256 } : {}),
      })
      void qc.invalidateQueries({ queryKey: schedulesKey(graphId) })
      onDone()
    } catch (e) {
      const err = e instanceof ApiError ? e : new ApiError(0, 'unknown')
      if (err.status === 428 && err.code === 'confirmation_required') setNeed((n) => ({ ...n, confirm: true }))
      else if (err.status === 428 && err.code === 'disclaimer_required') setNeed((n) => ({ ...n, accept: true }))
      else {
        if (err.status === 409 && err.code === 'machine_changed') {
          setConfirm(false)
          setAccept(false)
          // «Crear» no se reactiva hasta tener la versión nueva (si no, otro clic daría otro 409)
          await qc.invalidateQueries({ queryKey: ['machine', ref] }).catch(() => undefined)
        }
        setError(err)
      }
    } finally {
      setBusy(false)
    }
  }

  const serverCron = error?.code === 'cron_invalid' ? (() => {
    const code = (error.data as { problem?: { code?: string } } | undefined)?.problem?.code
    return t(`automation.cron.err.${code}`, { field: '', defaultValue: t('automation.cron.err.cron_syntax', { field: '' }) })
  })() : undefined

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (ready) void submit()
      }}
      className="flex flex-col gap-s3 rounded-md border border-line p-s3 text-14"
      aria-label={t('automation.schedules.new')}
    >
      <SelectInput label={t('automation.schedules.machine')} value={ref} onChange={(e) => pick(e.target.value)} required>
        <option value="">{t('automation.schedules.choose')}</option>
        {list.map((m) => (
          <option key={m.ref} value={m.ref}>
            {machineName(m, i18n.language)}
          </option>
        ))}
      </SelectInput>
      {machines.isSuccess && list.length === 0 && <p className="text-13 text-ink-2">{t('automation.schedules.no_machines')}</p>}
      {chosen && (
        <p className="text-13 text-ink-2" id={`${base}-inputs`}>
          {targets.length > 0 ? t('automation.schedules.inputs', { count: targets.length }) : t('automation.schedules.no_inputs')}
        </p>
      )}
      <CronField cron={cron} tz={tz} onCron={(v) => (setCronTouched(true), setCron(v))} onTz={setTz} serverError={serverCron} />
      {hooks.data && hooks.data.length > 0 && (
        <SelectInput label={t('automation.schedules.webhook')} hint={t('automation.schedules.webhook_hint')} value={hook} onChange={(e) => setHook(e.target.value)}>
          <option value="">{t('automation.schedules.webhook_none')}</option>
          {hooks.data.filter((h) => h.enabled).map((h) => (
            <option key={h.id} value={h.id}>
              {h.name}
            </option>
          ))}
        </SelectInput>
      )}
      {needConfirm && (
        <div>
          <label className="flex min-h-[44px] items-start gap-s2 pointer-fine:min-h-0">
            <input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} aria-describedby={`${base}-confirm`} className="mt-0.5 h-5 w-5 shrink-0 accent-[var(--accent)]" />
            {t('automation.confirm.schedule')}
          </label>
          {confirmSteps.length > 0 && (
            <ul id={`${base}-confirm`} className="mt-s1 list-disc pl-s8 text-13 text-ink-2">
              {confirmSteps.map((c) => (
                <li key={c.path}>
                  {nameOf(c.transform)}: {c.reasons.map((r) => t(`machines.launch.reason.${r}`)).join(', ')}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {needAccept && (
        <div className="rounded-md border border-warn p-s3">
          {pending.map((d) => (
            <p key={d.transform} className="mb-s2 text-13">
              <span className="block font-medium">{nameOf(d.transform)}</span>
              <span className="block whitespace-pre-line text-ink-2">{d.text}</span>
            </p>
          ))}
          <label className="flex min-h-[44px] items-center gap-s2 pointer-fine:min-h-0">
            <input type="checkbox" checked={accept} onChange={(e) => setAccept(e.target.checked)} className="h-5 w-5 accent-[var(--accent)]" />
            {t('machines.launch.accept_disclaimers')}
          </label>
        </div>
      )}
      {error && error.code !== 'cron_invalid' && (
        error.code === 'machine_changed' ? (
          <WarnNote>{t('automation.errors.machine_changed')}</WarnNote>
        ) : (
          <Alert>{t(`automation.errors.${error.code}`, { defaultValue: t('automation.errors.unknown') })}</Alert>
        )
      )}
      <div className="flex flex-wrap justify-end gap-s2">
        <Button onClick={onCancel}>{t('common.cancel')}</Button>
        <Button type="submit" variant="primary" loading={busy} disabled={!ready}>
          {t('automation.schedules.create')}
        </Button>
      </div>
    </form>
  )
}
