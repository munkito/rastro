import { useState } from 'react'
import type { FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { SelectInput, TextArea, TextInput } from '@/ui/Field'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import type { CaseInput } from '@/lib/types'
import { LEGAL_BASES } from '@/lib/types'
import { useFocusFirstInvalid } from '@/lib/useFocusInvalid'
import { serverIssueKey, validateCase, toInput } from './schema'
import type { CaseFormValues } from './schema'

interface Props {
  initial: CaseFormValues
  submitLabel: string
  pending: boolean
  error: unknown
  onSubmit: (input: CaseInput) => void
  onCancel: () => void
}

export function CaseForm({ initial, submitLabel, pending, error, onSubmit, onCancel }: Props) {
  const { t } = useTranslation()
  const [values, setValues] = useState<CaseFormValues>(initial)
  const [errors, setErrors] = useState<Partial<Record<keyof CaseFormValues, string>>>({})

  const set = <K extends keyof CaseFormValues>(k: K, v: CaseFormValues[K]) => setValues((p) => ({ ...p, [k]: v }))

  // Errores del servidor (422) junto a su campo; el resto, en un aviso general.
  const server = new Map<string, string>()
  let general: unknown = null
  if (error instanceof ApiError && error.code === 'validation' && error.issues.length > 0) {
    for (const i of error.issues) if (i.field) server.set(i.field, t(serverIssueKey(i.field)))
  } else if (error) {
    general = error
  }
  const { ref, request } = useFocusFirstInvalid(server.size > 0 ? error : null)
  const msg = (k: keyof CaseFormValues): string | undefined => {
    const local = errors[k]
    return local ? t(local) : server.get(k)
  }

  const submit = (ev: FormEvent) => {
    ev.preventDefault()
    const found = validateCase(values)
    setErrors(found)
    if (Object.keys(found).length === 0) onSubmit(toInput(values))
    else request()
  }

  const li = values.legal_basis === 'legitimate_interest'

  return (
    <form ref={ref} onSubmit={submit} noValidate className="flex flex-col gap-s4" aria-label={t('cases.form.aria')}>
      {general ? <Alert>{errorText(t, general)}</Alert> : null}
      <TextInput label={t('cases.fields.name')} required value={values.name} error={msg('name')} onChange={(e) => set('name', e.target.value)} maxLength={200} />
      <TextArea label={t('cases.fields.description')} value={values.description} error={msg('description')} onChange={(e) => set('description', e.target.value)} />
      <TextArea
        label={t('cases.fields.purpose')}
        hint={t('cases.hints.purpose')}
        required
        value={values.purpose}
        error={msg('purpose')}
        onChange={(e) => set('purpose', e.target.value)}
      />
      <SelectInput label={t('cases.fields.legal_basis')} required value={values.legal_basis} error={msg('legal_basis')} onChange={(e) => set('legal_basis', e.target.value as CaseFormValues['legal_basis'])}>
        <option value="">{t('cases.fields.choose')}</option>
        {LEGAL_BASES.map((b) => (
          <option key={b} value={b}>
            {t(`legal_basis.${b}`)}
          </option>
        ))}
      </SelectInput>
      {li && (
        <TextArea
          label={t('cases.fields.balancing')}
          hint={t('cases.hints.balancing')}
          required
          value={values.balancing_text}
          error={msg('balancing_text')}
          onChange={(e) => set('balancing_text', e.target.value)}
          rows={5}
        />
      )}
      <div className="grid gap-s4 sm:grid-cols-2">
        <TextInput label={t('cases.fields.review_date')} type="date" value={values.review_date} error={msg('review_date')} onChange={(e) => set('review_date', e.target.value)} />
        <TextInput label={t('cases.fields.retention_until')} type="date" required value={values.retention_until} error={msg('retention_until')} onChange={(e) => set('retention_until', e.target.value)} />
      </div>
      <TextInput label={t('cases.fields.tags')} hint={t('cases.hints.tags')} value={values.tags} error={msg('tags')} onChange={(e) => set('tags', e.target.value)} />
      <div className="flex flex-wrap gap-s2">
        <Button type="submit" variant="primary" loading={pending}>
          {submitLabel}
        </Button>
        <Button onClick={onCancel}>{t('common.cancel')}</Button>
      </div>
    </form>
  )
}
