import { useQuery } from '@tanstack/react-query'
import { useEffect, useId, useMemo, useState } from 'react'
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
    if (blockedGo || busy) return
    setBusy(true)
    const failed: string[] = []
    for (const c of chosen) {
      try {
        await useRuns.getState().run(c.t, [e.id], LIMITS[0], c.disclaimerPending && accept)
      } catch (err) {
        failed.push(`${c.t.display_name}: ${runErrorText(t, err)}`)
      }
    }
    setBusy(false)
    if (failed.length) setErrors(failed)
    else onClose()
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
        {q.isLoading && <p className="text-13 text-ink-2">{t('common.loading')}</p>}
        {q.isError && <Alert>{t('graph.consult.list_error')}</Alert>}
        {q.isSuccess && cs.length === 0 && <p className="text-13 text-ink-2">{t('graph.consult.none')}</p>}
        <ul className="grid gap-s2">
          {cs.map((c) => (
            <li key={c.t.id} className="grid gap-s1 rounded-md border border-line p-s2">
              <label className="flex items-start gap-s2">
                <input
                  type="checkbox"
                  className="mt-1 h-4 w-4 shrink-0 accent-[var(--accent)]"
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
                  {c.t.active && <span className="text-13 text-warn">{t('graph.consult.active_one')}</span>}
                  {c.t.personal_data && <span className="text-13 text-warn">{t('graph.consult.personal')}</span>}
                  {c.blocked && <span className="text-13 text-err">{t(`graph.consult.blocked.${c.blocked}`)}</span>}
                </span>
              </label>
              {c.disclaimerPending && picked.has(c.t.id) && !c.blocked && (
                <p className="whitespace-pre-line rounded-sm bg-panel-2 p-s2 text-13">{c.t.disclaimer}</p>
              )}
            </li>
          ))}
        </ul>
        {needsAccept && (
          <label htmlFor={acceptId} className="flex items-start gap-s2 text-14">
            <input id={acceptId} type="checkbox" className="mt-1 h-4 w-4 accent-[var(--accent)]" checked={accept} disabled={busy} onChange={(ev) => setAccept(ev.target.checked)} />
            {t('graph.consult.accept')}
          </label>
        )}
        {errors.length > 0 && (
          <Alert>
            <ul className="grid gap-s1">
              {errors.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          </Alert>
        )}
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
