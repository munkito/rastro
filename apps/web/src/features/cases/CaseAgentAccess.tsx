import { useId, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ApiError } from '@/lib/api'
import type { Case } from '@/lib/types'
import { Switch } from '@/features/admin/Switch'
import { Alert } from '@/ui/Alert'
import { setCaseAgentAccess } from './api'

/**
 * Interruptor «Acceso del agente» del caso (DESIGN_SYSTEM §18, docs/api/F7.md §5): apagado por defecto; solo el
 * dueño o un admin lo cambia. El cambio se ve al instante y vuelve atrás si el servidor lo rechaza.
 */
export function CaseAgentAccess({ caseId, value, canChange }: { caseId: string; value: boolean; canChange: boolean }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const key = ['case', caseId]
  const helpId = useId()
  const [error, setError] = useState<string | null>(null)
  const k = 'cases.agent_access.'
  const patch = (v: boolean) => qc.setQueryData<Case>(key, (c) => (c ? { ...c, agent_access: v } : c))
  const change = useMutation({
    mutationFn: (v: boolean) => setCaseAgentAccess(caseId, v),
    onMutate: (v) => {
      setError(null)
      patch(v)
      return { before: value }
    },
    onError: (e, _v, ctx) => {
      patch(ctx?.before ?? value)
      setError(t(e instanceof ApiError && e.status === 403 ? `${k}forbidden` : `${k}failed`))
    },
    onSuccess: (c) => qc.setQueryData<Case>(key, (old) => (old ? { ...old, agent_access: c.agent_access } : old)),
  })
  return (
    <div className="flex flex-col gap-s1">
      <div title={canChange ? undefined : t(`${k}owner_only`)}>
        <Switch label={t(`${k}label`)} checked={value} disabled={!canChange} busy={change.isPending} describedBy={helpId} showState stateText={{ on: t(`${k}on`), off: t(`${k}off`) }} onChange={(v) => change.mutate(v)} />
      </div>
      <p id={helpId} className="text-13 text-ink-2">
        {t(`${k}help`)} {!canChange && t(`${k}owner_only`)}
      </p>
      {error && <Alert>{error}</Alert>}
    </div>
  )
}
