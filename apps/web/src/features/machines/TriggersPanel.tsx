import './automationTexts'
import './texts'
import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Switch } from '@/features/admin/Switch'
import { useGraphStore } from '@/features/graph/store'
import { ApiError } from '@/lib/api'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { listTriggers, setTrigger, triggersKey } from './automationApi'
import type { ConfirmReason, GraphTrigger, TriggerDecl } from './automationApi'
import { getMachine, listMachines } from './api'
import { requirementsOf, useTransformIndex } from './MachineChips'
import { machineName, MACHINES_KEY } from './MachinesPage'
import { WarnNote } from './WarnNote'

const TYPE_WHEN = /^\s*entity\.type\s*==\s*'([^']+)'\s*$/

/** Motivos por los que activar pide confirmación: los transforms de los triggers gastan cuota o tratan datos personales. */
function reasonsOf(decls: TriggerDecl[], byId: ReturnType<typeof useTransformIndex>['byId']): ConfirmReason[] {
  const req = requirementsOf(decls.map((d) => d.run), byId)
  return [...(req.key ? (['api_key'] as const) : []), ...(req.personal ? (['personal_data'] as const) : [])]
}

/**
 * Pestaña «Triggers» del panel de automatización (F5-14, DESIGN_SYSTEM §17.2): las machines del caso con triggers,
 * cada una con su interruptor. Un trigger solo actúa si alguien con escritura lo activa aquí, y corre como quien lo
 * activó; si gasta cuota o trata datos personales, activarlo pide confirmación en línea.
 */
export function TriggersPanel({ graphId, readOnly }: { graphId: string; readOnly: boolean }) {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const { byId, nameOf } = useTransformIndex()
  const q = useQuery({ queryKey: triggersKey(graphId), queryFn: () => listTriggers(graphId) })
  const machines = useQuery({ queryKey: MACHINES_KEY, queryFn: listMachines, staleTime: 30_000 })
  const types = useGraphStore((s) => s.types)
  const [busy, setBusy] = useState<string | null>(null)
  const [confirming, setConfirming] = useState<{ ref: string; reasons: ConfirmReason[] } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notices, setNotices] = useState<{ ref: string; items: { transform: string; text: string }[] } | null>(null)
  const [accept, setAccept] = useState(false)
  const [paused, setPaused] = useState(false)
  const [changed, setChanged] = useState<string | null>(null)
  // la huella de la versión que se enseñó al activar: la confirmación vale para esa y no para otra
  const reviewed = useRef<Record<string, string>>({})
  const confirmRef = useRef<HTMLDivElement>(null)
  const noticesRef = useRef<HTMLDivElement>(null)
  const opener = useRef<HTMLElement | null>(null)
  const wasOpen = useRef(false)
  // los avisos y la confirmación reciben el foco al aparecer; al cerrarse, vuelve al interruptor que los abrió
  useEffect(() => {
    const open = confirming !== null || notices !== null
    if (notices) noticesRef.current?.focus()
    else if (confirming) confirmRef.current?.focus()
    else if (wasOpen.current && opener.current?.isConnected) opener.current.focus()
    wasOpen.current = open
  }, [confirming, notices])

  // las que el servidor no devuelve (nadie las ha activado nunca) salen como inactivas
  const known = Array.isArray(q.data) ? q.data : []
  const extra: GraphTrigger[] = (Array.isArray(machines.data) ? machines.data : [])
    .filter((m) => m.triggers > 0 && !known.some((k) => k.machine_ref === m.ref))
    .map((m) => ({ machine_ref: m.ref, display_name: machineName(m, i18n.language), enabled: false, enabled_by: null, confirmed: false, disabled_reason: null, triggers: [] }))
  const rows = [...known, ...extra]
  const globallyOff = paused || known.some((r) => r.globally_disabled)

  const put = async (row: GraphTrigger, enabled: boolean, confirm: boolean, accepted = false) => {
    setBusy(row.machine_ref)
    setError(null)
    setChanged(null)
    const sha = enabled ? reviewed.current[row.machine_ref] : undefined
    try {
      const out = await setTrigger(graphId, row.machine_ref, { enabled, confirm, ...(accepted ? { disclaimers_accepted: true } : {}), ...(sha ? { definition_sha256: sha } : {}) })
      delete reviewed.current[row.machine_ref]
      setConfirming(null)
      setNotices(null)
      if (out.globally_disabled) setPaused(true)
      qc.setQueryData<GraphTrigger[]>(triggersKey(graphId), (old) => {
        const list = Array.isArray(old) ? old : []
        return list.some((r) => r.machine_ref === row.machine_ref) ? list.map((r) => (r.machine_ref === row.machine_ref ? { ...r, ...out } : r)) : [...list, out]
      })
    } catch (e) {
      if (e instanceof ApiError && e.status === 428 && e.code === 'confirmation_required') {
        const r = (e.data as { reasons?: ConfirmReason[] } | undefined)?.reasons
        setConfirming({ ref: row.machine_ref, reasons: Array.isArray(r) ? r : [] })
      } else if (e instanceof ApiError && e.status === 428 && e.code === 'disclaimer_required') {
        const l = (e.data as { disclaimers?: { transform: string; text: string }[] } | undefined)?.disclaimers
        setNotices({ ref: row.machine_ref, items: Array.isArray(l) ? l : [] })
        setAccept(false)
      } else if (e instanceof ApiError && e.status === 409 && e.code === 'machine_changed') {
        // la confirmación valía para otra versión: se descarta, se recarga la lista y hay que revisarla y confirmar de nuevo
        delete reviewed.current[row.machine_ref]
        setConfirming(null)
        setNotices(null)
        setAccept(false)
        setChanged(row.machine_ref)
        await qc.invalidateQueries({ queryKey: triggersKey(graphId) }).catch(() => undefined)
      } else setError(e instanceof ApiError ? e.code : 'unknown')
    } finally {
      setBusy(null)
    }
  }

  const toggle = async (row: GraphTrigger, on: boolean) => {
    if (document.activeElement instanceof HTMLElement && document.activeElement !== document.body) opener.current = document.activeElement
    if (!on) return void put(row, false, false)
    setChanged(null)
    if (row.definition_sha256) reviewed.current[row.machine_ref] = row.definition_sha256
    else {
      // todavía sin fila en el servidor: la huella sale del detalle de la machine, que es lo que se revisa
      setBusy(row.machine_ref)
      const sha = await getMachine(row.machine_ref)
        .then((m) => m.definition_sha256, () => null)
        .finally(() => setBusy(null))
      if (!sha) return void setError('unknown')
      reviewed.current[row.machine_ref] = sha
    }
    const reasons = reasonsOf(row.triggers, byId)
    if (reasons.length) setConfirming({ ref: row.machine_ref, reasons })
    else void put(row, true, false)
  }

  const typeName = (id: string) => {
    const ty = types[id]
    return ty ? (i18n.language === 'en' && ty.display_name_en ? ty.display_name_en : ty.display_name) : id
  }

  return (
    <div className="flex flex-col gap-s3 text-14">
      <p className="text-ink-2">{t('automation.triggers.intro')}</p>
      {readOnly && <p className="text-13 text-ink-2">{t('automation.read_only')}</p>}
      {globallyOff && <WarnNote>{t('automation.triggers.global_off')}</WarnNote>}
      {error && <Alert>{t(`automation.errors.${error}`, { defaultValue: t('automation.errors.unknown') })}</Alert>}
      {q.isLoading && <p role="status" className="text-ink-2">{t('common.loading')}</p>}
      {q.isError && (
        <Alert>
          <p>{t('automation.triggers.load_error')}</p>
          <Button variant="secondary" className="mt-s2" onClick={() => void q.refetch()}>
            {t('automation.retry')}
          </Button>
        </Alert>
      )}
      {!q.isLoading && !q.isError && rows.length === 0 && <p className="text-ink-2">{t('automation.triggers.empty')}</p>}
      <ul className="flex flex-col gap-s3">
        {rows.map((r) => {
          const name = r.display_name
          return (
            <li key={r.machine_ref} className="rounded-md border border-line p-s3">
              <div className="flex items-center justify-between gap-s2">
                <span className="min-w-0 break-words font-medium">{name}</span>
                <Switch
                  label={t('automation.triggers.switch', { name })}
                  hideLabel
                  showState
                  stateText={{ on: t('automation.triggers.on'), off: t('automation.triggers.off') }}
                  checked={r.enabled}
                  busy={busy === r.machine_ref}
                  disabled={readOnly}
                  onChange={(on) => void toggle(r, on)}
                />
              </div>
              {r.triggers.map((d, i) => {
                const m = TYPE_WHEN.exec(d.when)
                return (
                  <div key={i} className="mt-s2 text-13">
                    <p>{m ? t('automation.triggers.when_type', { type: typeName(m[1]!) }) : t('automation.triggers.when_expr')}</p>
                    <p className="text-ink-2">{t('automation.triggers.runs', { name: nameOf(d.run), count: d.limit ?? 12 })}</p>
                    {!m && <code className="mt-s1 block break-words font-mono text-12 text-ink-2">{d.when}</code>}
                  </div>
                )
              })}
              {r.enabled && r.enabled_by && <p className="mt-s2 text-13 text-ink-2">{t('automation.triggers.enabled_by', { name: r.enabled_by.username ?? '—' })}</p>}
              {!r.enabled && r.disabled_reason && (
                <div className="mt-s2">
                  <WarnNote>{t(`automation.triggers.stopped.${r.disabled_reason}`, { defaultValue: t('automation.triggers.stopped.other') })}</WarnNote>
                </div>
              )}
              {changed === r.machine_ref && (
                <div className="mt-s2">
                  <WarnNote>{t('automation.triggers.changed')}</WarnNote>
                </div>
              )}
              {notices?.ref === r.machine_ref && (
                <div ref={noticesRef} tabIndex={-1} role="group" aria-label={t('automation.confirm.notices')} className="mt-s3 rounded-md border border-warn p-s3 text-13 outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">
                  <p className="font-medium">{t('automation.confirm.notices')}</p>
                  {notices.items.map((d) => (
                    <p key={d.transform} className="mt-s1">
                      <span className="block font-medium">{nameOf(d.transform)}</span>
                      <span className="block whitespace-pre-line text-ink-2">{d.text}</span>
                    </p>
                  ))}
                  <label className="mt-s2 flex min-h-[44px] items-center gap-s2 pointer-fine:min-h-0">
                    <input type="checkbox" checked={accept} onChange={(e) => setAccept(e.target.checked)} className="h-5 w-5 accent-[var(--accent)]" />
                    {t('machines.launch.accept_disclaimers')}
                  </label>
                  <div className="mt-s2 flex flex-wrap justify-end gap-s2">
                    <Button onClick={() => setNotices(null)}>{t('common.cancel')}</Button>
                    <Button variant="primary" disabled={!accept} loading={busy === r.machine_ref} onClick={() => void put(r, true, true, true)}>
                      {t('automation.confirm.enable')}
                    </Button>
                  </div>
                </div>
              )}
              {confirming?.ref === r.machine_ref && (
                <div ref={confirmRef} tabIndex={-1} role="group" aria-label={t('automation.confirm.title')} className="mt-s3 rounded-md border border-warn p-s3 text-13 outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">
                  <p className="font-medium">{t('automation.confirm.title')}</p>
                  <p className="mt-s1">{t('automation.confirm.trigger')}</p>
                  {confirming.reasons.length > 0 && (
                    <ul className="mt-s1 list-disc pl-s5 text-ink-2">
                      {confirming.reasons.map((x) => (
                        <li key={x}>{t(`machines.launch.reason.${x}`)}</li>
                      ))}
                    </ul>
                  )}
                  <div className="mt-s2 flex flex-wrap justify-end gap-s2">
                    <Button onClick={() => setConfirming(null)}>{t('common.cancel')}</Button>
                    <Button variant="primary" loading={busy === r.machine_ref} onClick={() => void put(r, true, true, accept)}>
                      {t('automation.confirm.enable')}
                    </Button>
                  </div>
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}
