import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { TextInput } from '@/ui/Field'
import { errorText } from '@/lib/errors'
import { deleteCase } from './api'

interface Props {
  open: boolean
  caseId: string
  caseName: string
  onClose: () => void
}

export function DeleteCaseDialog({ open, caseId, caseName, onClose }: Props) {
  const { t } = useTranslation()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [typed, setTyped] = useState('')
  const del = useMutation({
    mutationFn: () => deleteCase(caseId, typed),
    onSuccess: () => {
      qc.removeQueries({ queryKey: ['case', caseId] })
      void qc.invalidateQueries({ queryKey: ['cases'] })
      nav('/cases')
    },
  })
  const matches = typed === caseName
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (matches) del.mutate()
  }
  return (
    <Dialog open={open} title={t('cases.delete_title')} onClose={onClose}>
      <form onSubmit={submit} className="flex flex-col gap-s4">
        <p className="text-16">{t('cases.delete_body', { name: caseName })}</p>
        <TextInput label={t('cases.delete_type')} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
        {del.error ? <Alert>{errorText(t, del.error)}</Alert> : null}
        <div className="flex gap-s2">
          <Button type="submit" variant="danger" size="lg" disabled={!matches} loading={del.isPending}>
            {t('cases.delete_confirm')}
          </Button>
          <Button size="lg" onClick={onClose}>
            {t('common.cancel')}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
