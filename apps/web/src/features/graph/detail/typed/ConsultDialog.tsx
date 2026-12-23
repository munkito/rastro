import { useQuery } from '@tanstack/react-query'
import { AlertCircle, TriangleAlert } from 'lucide-react'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { listTransforms, LIMITS } from '../../../transforms/api'
import { runErrorText } from '../../../transforms/runError'
import { useRuns } from '../../../transforms/runs'
import { TransformMarks } from '../../../transforms/TransformMarks'
import type { Entity } from '../../sync/types'
import { candidates, preselected, type Candidate, type ConsultInfo } from './consult'

function Note({ kind, children }: { kind: 'warn' | 'err'; children: ReactNode }) {
  const Icon = kind === 'warn' ? TriangleAlert : AlertCircle
  return (
    <span className={`flex items-start gap-s1 text-13 ${kind === 'warn' ? 'text-warn' : 'text-err'}`}>
      <Icon size={14} strokeWidth={1.75} className="mt-0.5 shrink-0" aria-hidden />
      <span>{children}</span>
    </span>
  )
}

/**
 * «Consultar esta entidad» (F6c-02, D4): lista los transforms que traen los datos del panel, con lo que gasta cada uno
 * y, si alguno es activo, el aviso de que deja rastro en el objetivo. Cancelar no lanza nada; cada transform marcado
 * es una ejecución normal, auditada como las del menú.
 */
export function ConsultDialog({ entity: e, from, onClose }: { entity: Entity; from: string[] | null; onClose: () => void }) {
  const { t } = useTranslation()
  const open = from !== null
  const types = [e.type_id]
  const q = useQuery({ queryKey: ['transforms', types], queryFn: () => listTransforms(types), enabled: open })
  const cs = useMemo(() => candidates((q.data ?? []) as ConsultInfo[], from ?? []), [q.data, from])
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [accept, setAccept] = useState(false)
  const [busy, setBusy] = useState(false)
  const [errors, setErrors] = useState<string[]>([])
  const acceptId = useId()
  // un doble clic llega antes de que React pinte `busy`: el ref lo corta en el acto
  const running = useRef(false)
  useEffect(() => {
    setPicked(preselected(cs))
    setAccept(false)
    setErrors([])
  }, [cs])

  const chosen = cs.filter((c) => picked.has(c.t.id) && !c.blocked)
  const anyActive = chosen.some((c) => c.t.active)
  const needsAccept = chosen.some((c) => c.disclaimerPending)
  const toggle = (id: string) => setPicked((s) => (s.has(id) ? new Set([...s].filter((x) => x !== id)) : new Set([...s, id])))

  const blockedGo = chosen.length === 0 || (needsAccept && !accept)
  const go = async () => {
    if (blockedGo || running.current) return
    running.current = true
    setBusy(true)
    const failed: string[] = []
    const failedIds = new Set<string>()
    for (const c of chosen) {
      try {
        await useRuns.getState().run(c.t, [e.id], LIMITS[0], c.disclaimerPending && accept)
      } catch (err) {
        failed.push(`${c.t.display_name}: ${runErrorText(t, err)}`)
        failedIds.add(c.t.id)
      }
    }
    setBusy(false)
    // si todo salió, el diálogo se cierra y no se vuelve a lanzar aunque llegue otro clic; si algo falló, se puede reintentar
    if (failed.length) {
      running.current = false
      setPicked(failedIds) // reintentar solo lanza los que fallaron
      setErrors(failed)
    } else onClose()
  }

  const spendText = (c: Candidate) => {
    const parts = []
    if (c.spends) parts.push(t('graph.consult.spends', { source: c.t.source }))
    const { daily, monthly, used } = c.t.quota
    if (daily !== null) parts.push(t('graph.consult.left_day', { count: Math.max(daily - used.day, 0) }))
    if (monthly !== null) parts.push(t('graph.consult.left_month', { count: Math.max(monthly - used.month, 0) }))
    return parts.length ? parts.join(' · ') : t('graph.consult.free')
  }

  return (
    <Dialog open={open} wide title={t('graph.consult.title', { value: e.value })} onClose={() => !busy && onClose()}>
      <div className="grid gap-s4">
        <p className="text-14">{t('graph.consult.intro')}</p>
        {anyActive && <Alert kind="warn">{t('graph.consult.active_warning')}</Alert>}
        {q.isLoading && <p role="status" className="text-13 text-ink-2">{t('common.loading')}</p>}
        {q.isError && <Alert>{t('graph.consult.list_error')}</Alert>}
        {q.isSuccess && cs.length === 0 && <p className="text-13 text-ink-2">{t('graph.consult.none')}</p>}
        <ul className="grid gap-s2">
          {cs.map((c) => (
            <li key={c.t.id} className="grid gap-s1 rounded-md border border-line p-s2">
              <label className="flex min-h-11 cursor-pointer items-start gap-s2 pointer-fine:min-h-0">
                <input
                  type="checkbox"
                  className="mt-0.5 size-5 shrink-0 accent-[var(--accent)] pointer-fine:mt-1 pointer-fine:size-4"
                  checked={picked.has(c.t.id) && !c.blocked}
                  disabled={busy || c.blocked !== null}
                  onChange={() => toggle(c.t.id)}
                />
                <span className="grid min-w-0 gap-s1">
                  <span className="flex flex-wrap items-center gap-s2 text-14 font-medium">
                    {c.t.display_name}
                    <TransformMarks tr={c.t} />
                  </span>
                  <span className="text-13 text-ink-2">
                    {c.t.source} · {spendText(c)}
                  </span>
                  {c.t.active && <Note kind="warn">{t('graph.consult.active_one')}</Note>}
                  {c.t.personal_data && <Note kind="warn">{t('graph.consult.personal')}</Note>}
                  {c.blocked && <Note kind="err">{t(`graph.consult.blocked.${c.blocked}`)}</Note>}
                </span>
              </label>
              {c.disclaimerPending && picked.has(c.t.id) && !c.blocked && (
                <p role="note" aria-label={t('graph.consult.terms', { name: c.t.display_name })} className="whitespace-pre-line rounded-sm bg-panel-2 p-s2 text-13">{c.t.disclaimer}</p>
              )}
            </li>
          ))}
        </ul>
        {needsAccept && (
          <label htmlFor={acceptId} className="flex min-h-11 cursor-pointer items-start gap-s2 text-14 pointer-fine:min-h-0">
            <input id={acceptId} type="checkbox" className="mt-0.5 size-5 shrink-0 accent-[var(--accent)] pointer-fine:mt-1 pointer-fine:size-4" checked={accept} disabled={busy} onChange={(ev) => setAccept(ev.target.checked)} />
            {t('graph.consult.accept')}
          </label>
        )}
        {errors.length > 0 && (
          <Alert>
            <ul className="grid gap-s1">
              {errors.map((x, i) => (
                <li key={i}>{x}</li>
              ))}
            </ul>
          </Alert>
        )}
        <p aria-live="polite" className="text-13 text-ink-2">
          {q.isSuccess && cs.length > 0 && (chosen.length === 0 ? t('graph.consult.need_pick') : needsAccept && !accept ? t('graph.consult.need_accept') : '')}
        </p>
        <div className="flex justify-end gap-s2">
          <Button onClick={onClose} disabled={busy}>
            {t('common.cancel')}
          </Button>
          <Button variant="primary" loading={busy} aria-disabled={blockedGo ? true : undefined} onClick={() => void go()}>
            {t('graph.consult.go', { count: chosen.length })}
          </Button>
        </div>
      </div>
    </Dialog>
  )
}
