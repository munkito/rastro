import './automationTexts'
import { useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useMe } from '@/features/auth/useAuth'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { listSchedules, schedulesKey } from './automationApi'
import { ScheduleForm } from './ScheduleForm'
import { ScheduleRow } from './ScheduleRow'

/**
 * Pestaña «Programación» del panel de automatización (F5-18, DESIGN_SYSTEM §17.2): ejecuciones periódicas de una
 * machine sobre unas entidades, con cron y zona horaria. Solo su autor o un administrador las pausa o las borra.
 */
export function SchedulesPanel({ graphId, readOnly }: { graphId: string; readOnly: boolean }) {
  const { t } = useTranslation()
  const me = useMe().data
  const q = useQuery({ queryKey: schedulesKey(graphId), queryFn: () => listSchedules(graphId) })
  const [adding, setAdding] = useState(false)
  const [created, setCreated] = useState(false)
  const newBtn = useRef<HTMLButtonElement>(null)
  const notice = useRef<HTMLDivElement>(null)
  const wasAdding = useRef(false)
  // al cerrar el formulario el foco no se pierde: va al aviso de «creada» o, si se canceló, a «Nueva programación»
  useEffect(() => {
    if (wasAdding.current && !adding) (created ? notice.current : newBtn.current)?.focus()
    wasAdding.current = adding
  }, [adding, created])
  const rows = Array.isArray(q.data) ? q.data : []
  return (
    <div className="flex flex-col gap-s3 text-14">
      <p className="text-ink-2">{t('automation.schedules.intro')}</p>
      {readOnly && <p className="text-13 text-ink-2">{t('automation.read_only')}</p>}
      {!readOnly && !adding && (
        <div>
          <Button ref={newBtn} variant="primary" onClick={() => (setCreated(false), setAdding(true))}>
            <Plus size={16} strokeWidth={1.75} aria-hidden />
            {t('automation.schedules.new')}
          </Button>
        </div>
      )}
      <div ref={notice} tabIndex={-1} className="outline-none">
        {created && !adding && <Alert kind="ok">{t('automation.schedules.created')}</Alert>}
      </div>
      {adding && <ScheduleForm graphId={graphId} onDone={() => (setCreated(true), setAdding(false))} onCancel={() => setAdding(false)} />}
      {q.isLoading && <p role="status" className="text-ink-2">{t('common.loading')}</p>}
      {q.isError && (
        <Alert>
          <p>{t('automation.schedules.load_error')}</p>
          <Button variant="secondary" className="mt-s2" onClick={() => void q.refetch()}>
            {t('automation.retry')}
          </Button>
        </Alert>
      )}
      {q.isSuccess && rows.length === 0 && !adding && <p className="text-ink-2">{t('automation.schedules.empty')}</p>}
      <ul className="flex flex-col gap-s3">
        {rows.map((s) => (
          <ScheduleRow key={s.id} s={s} canEdit={!readOnly && (s.created_by?.id === me?.id || me?.role === 'admin')} />
        ))}
      </ul>
    </div>
  )
}
