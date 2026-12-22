import './texts'
import { useEffect, useId, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import { Alert } from '@/ui/Alert'
import { WarnNote } from './WarnNote'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { getMachine, getMachineRun } from './api'
import type { MachineDetail, MachineDisclaimer } from './api'
import { MachineChips, requirementsOf, useTransformIndex } from './MachineChips'
import { machineName } from './MachinesPage'
import { useTypeName } from './typeNames'
import { StepNumber } from './StepNumber'
import { defSteps, stepKind, stepText, stepTransforms } from './steps'
import { useMachineRuns } from './useMachineRuns'

const KNOWN = new Set(['machine_unavailable', 'legal_basis_required', 'forbidden', 'not_applicable', 'invalid_entity_count', 'entity_not_found', 'not_found', 'machine_changed'])

/** Diálogo «Lanzar machine» (F5-07, DESIGN_SYSTEM §17.2). Lo abre la sección «Machines» del menú contextual. */
export function LaunchMachineDialog() {
  const launching = useMachineRuns((s) => s.launching)
  const { t } = useTranslation()
  const close = () => useMachineRuns.getState().closeLaunch()
  return (
    <Dialog open={launching !== null} title={t('machines.launch.title')} onClose={close} wide>
      {launching && <Body key={`${launching.ref}:${launching.ids.join()}`} machineRef={launching.ref} ids={launching.ids} onClose={close} />}
    </Dialog>
  )
}

function Body({ machineRef, ids, onClose }: { machineRef: string; ids: string[]; onClose: () => void }) {
  const { t } = useTranslation()
  const q = useQuery({ queryKey: ['machine', machineRef], queryFn: () => getMachine(machineRef) })
  // tras un 409 se recarga la machine: si esa recarga falla, se sigue mostrando el formulario con su aviso
  if (q.error && !q.data) return <Alert>{t('machines.launch.load_error')}</Alert>
  if (!q.data)
    return (
      <p role="status" className="text-14 text-ink-2">
        {t('machines.launch.loading')}
      </p>
    )
  return <Form detail={q.data} ids={ids} onClose={onClose} />
}

function Form({ detail, ids, onClose }: { detail: MachineDetail; ids: string[]; onClose: () => void }) {
  const { t, i18n } = useTranslation()
  const { byId, nameOf } = useTransformIndex()
  const typeOf = useTypeName()
  const base = useId()
  const qc = useQueryClient()
  const root = useRef<HTMLDivElement>(null)
  const [confirm, setConfirm] = useState(false)
  const [accept, setAccept] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)
  // los avisos pendientes: los del detalle o, tras un 428, los que manda la API
  const [extra, setExtra] = useState<MachineDisclaimer[]>([])
  const pending = [...detail.disclaimers.filter((d) => !d.accepted), ...extra.filter((e) => !detail.disclaimers.some((d) => d.transform === e.transform && !d.accepted))]
  const steps = defSteps(detail.definition)
  const needAccept = pending.length > 0 && !accept
  // el formulario llega tras el «cargando», cuando el foco estaba en el diálogo: pasa al primer control (o «Cancelar»)
  useEffect(() => {
    const active = document.activeElement
    if (active && active.getAttribute('role') !== 'dialog' && active !== document.body) return
    root.current?.querySelector<HTMLElement>('input:not([disabled]), button:not([disabled])')?.focus()
  }, [])

  const go = async () => {
    setBusy(true)
    setError(null)
    try {
      await useMachineRuns.getState().launch({
        machine_ref: detail.ref,
        entity_ids: ids,
        confirm,
        disclaimers_accepted: pending.length > 0 && accept,
        // la confirmación vale para la versión revisada: si cambió, la API responde 409 machine_changed
        ...(detail.definition_sha256 ? { definition_sha256: detail.definition_sha256 } : {}),
      })
    } catch (e) {
      if (e instanceof ApiError && e.status === 428 && e.code === 'disclaimer_required') {
        const list = (e.data as { disclaimers?: { transform: string; text: string }[] } | undefined)?.disclaimers
        setExtra(Array.isArray(list) ? list.map((d) => ({ ...d, accepted: false })) : [])
        setAccept(false)
      } else {
        if (e instanceof ApiError && e.status === 409 && e.code === 'machine_changed') {
          setConfirm(false)
          setAccept(false)
          // «Lanzar» sigue desactivado hasta tener la versión nueva (si no, otro clic daría otro 409)
          await qc.invalidateQueries({ queryKey: ['machine', detail.ref] }).catch(() => undefined)
        }
        setError(e instanceof ApiError ? e : new ApiError(0, 'unknown'))
      }
    } finally {
      setBusy(false)
    }
  }

  const showActive = async () => {
    const runId = (error?.data as { run_id?: string } | undefined)?.run_id
    if (runId) {
      try {
        await useMachineRuns.getState().attach(await getMachineRun(runId))
      } catch {
        /* si ya no existe, no hay nada que enseñar */
      }
    }
    onClose()
  }

  return (
    <div ref={root} className="flex flex-col gap-s4 text-14">
      <div>
        <p className="text-16 font-semibold">{machineName(detail, i18n.language)}</p>
        {detail.description && <p className="text-ink-2">{detail.description}</p>}
        <p className="mt-s1">{t('machines.launch.targets', { count: ids.length })}</p>
      </div>
      <section aria-labelledby={`${base}-steps`}>
        <h3 id={`${base}-steps`} className="mb-s2 text-13 font-semibold text-ink-2">
          {t('machines.launch.steps')}
        </h3>
        {steps.length === 0 ? (
          <p className="text-ink-2">{t('machines.steps_count', { count: detail.steps })}</p>
        ) : (
          <ol className="flex flex-col gap-s2">
            {steps.map((s, i) => {
              const txt = stepText(t, s, stepKind(s), nameOf, typeOf)
              return (
                <li key={i} className="flex items-start gap-s2">
                  <StepNumber index={i} />
                  <span className="min-w-0 flex-1">
                    <span className="block">{txt.name}</span>
                    {txt.detail && <span className="block break-words font-mono text-12 text-ink-2">{txt.detail}</span>}
                  </span>
                  <MachineChips req={requirementsOf(stepTransforms(s), byId)} />
                </li>
              )
            })}
          </ol>
        )}
      </section>
      {pending.length > 0 && (
        <section aria-labelledby={`${base}-disc`} className="rounded-md border border-warn p-s3">
          <h3 id={`${base}-disc`} className="mb-s2 text-13 font-semibold">
            {t('machines.launch.disclaimers')}
          </h3>
          <ul className="mb-s2 flex flex-col gap-s2">
            {pending.map((d) => (
              <li key={d.transform}>
                <span className="block font-medium">{nameOf(d.transform)}</span>
                <span className="block whitespace-pre-line text-ink-2">{d.text}</span>
              </li>
            ))}
          </ul>
          <label className="flex min-h-[44px] items-center gap-s2 pointer-fine:min-h-0">
            <input type="checkbox" checked={accept} onChange={(e) => setAccept(e.target.checked)} className="h-5 w-5 accent-[var(--accent)]" />
            {t('machines.launch.accept_disclaimers')}
          </label>
        </section>
      )}
      {detail.confirm_steps.length > 0 && (
        <div>
          <label className="flex min-h-[44px] items-start gap-s2 pointer-fine:min-h-0">
            <input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} aria-describedby={`${base}-confirm`} className="mt-0.5 h-5 w-5 shrink-0 accent-[var(--accent)]" />
            {t('machines.launch.confirm')}
          </label>
          <div id={`${base}-confirm`} className="mt-s1 pl-s6 text-13 text-ink-2">
            <p>{t('machines.launch.confirm_list')}</p>
            <ul className="list-disc pl-s4">
              {detail.confirm_steps.map((c) => (
                <li key={c.path}>
                  {nameOf(c.transform)}: {c.reasons.map((r) => t(`machines.launch.reason.${r}`)).join(', ')}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
      {!detail.available && !error && <Alert>{t('machines.launch.error.machine_unavailable')}</Alert>}
      {error?.code === 'machine_run_active' ? (
        <Alert>
          <span className="mr-s2">{t('machines.launch.active')}</span>
          <Button variant="secondary" onClick={() => void showActive()}>
            {t('machines.launch.show_active')}
          </Button>
        </Alert>
      ) : error?.code === 'machine_changed' ? (
        <WarnNote>{t('machines.launch.error.machine_changed')}</WarnNote>
      ) : error ? (
        <Alert>{KNOWN.has(error.code) ? t(`machines.launch.error.${error.code}`) : errorText(t, error)}</Alert>
      ) : null}
      {needAccept && <p className="text-13 text-ink-2">{t('machines.launch.need_accept')}</p>}
      <div className="flex flex-wrap justify-end gap-s2">
        <Button onClick={onClose}>{t('common.cancel')}</Button>
        <Button variant="primary" size="lg" loading={busy} disabled={needAccept || !detail.available} onClick={() => void go()}>
          {t('machines.launch.go')}
        </Button>
      </div>
    </div>
  )
}
