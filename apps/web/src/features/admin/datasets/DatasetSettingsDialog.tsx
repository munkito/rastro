import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { TextInput } from '@/ui/Field'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import { Switch } from '../Switch'
import { DATASETS_KEY, patchDataset } from './api'
import type { Dataset, DatasetSetting, SettingPatch } from './api'

const asText = (v: DatasetSetting['value']) => (v === null || v === undefined ? '' : String(v))

/** Valor tecleado → valor del tipo declarado; `'bad'` si no vale. */
function parse(s: DatasetSetting, raw: string | boolean): SettingPatch[string] | 'bad' {
  if (s.type === 'boolean') return raw === true
  const text = String(raw).trim()
  if (s.type === 'string') return text
  if (text === '') return 'bad'
  const n = Number(text)
  if (!Number.isFinite(n) || (s.type === 'integer' && !Number.isInteger(n))) return 'bad'
  return n
}

/** Diálogo estrecho con los settings declarados del conjunto. Los de texto son visibles (no son secretos). */
export function DatasetSettingsDialog({ dataset, name, onClose }: { dataset: Dataset; name: string; onClose: () => void }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const [vals, setVals] = useState<Record<string, string | boolean>>(() =>
    Object.fromEntries(dataset.settings.map((s) => [s.name, s.type === 'boolean' ? s.value === true : asText(s.value)])),
  )
  const [errs, setErrs] = useState<Record<string, string>>({})
  const save = useMutation({
    mutationFn: (settings: SettingPatch) => patchDataset(dataset.id, { settings }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: DATASETS_KEY })
      onClose()
    },
    onError: (e) => {
      const bad = e instanceof ApiError && e.code === 'invalid_setting' ? (e.data as { setting?: string } | undefined)?.setting : undefined
      if (bad) setErrs({ [bad]: t('datasets.settings.invalid') })
    },
  })
  const field = save.error instanceof ApiError && save.error.code === 'invalid_setting' && (save.error.data as { setting?: string } | undefined)?.setting
  const submit = (e: FormEvent) => {
    e.preventDefault()
    const next: Record<string, string> = {}
    const patch: SettingPatch = {}
    for (const s of dataset.settings) {
      const v = parse(s, vals[s.name] ?? '')
      if (v === 'bad') next[s.name] = t('datasets.settings.invalid')
      else if (v !== s.value) patch[s.name] = v
    }
    setErrs(next)
    if (Object.keys(next).length) return
    if (Object.keys(patch).length === 0) return onClose()
    save.mutate(patch)
  }
  return (
    <Dialog open title={t('datasets.settings.title', { name })} onClose={onClose}>
      <form onSubmit={submit} noValidate className="grid gap-s3">
        {dataset.settings.length === 0 && <p className="text-14 text-ink-2">{t('datasets.settings.none')}</p>}
        {dataset.settings.map((s) =>
          s.type === 'boolean' ? (
            <div key={s.name}>
              <Switch label={s.name} checked={vals[s.name] === true} onChange={(v) => setVals({ ...vals, [s.name]: v })} showState />
              {s.description && <p className="text-13 text-ink-2">{s.description}</p>}
            </div>
          ) : (
            <TextInput
              key={s.name}
              label={s.name}
              hint={s.description || undefined}
              error={errs[s.name]}
              value={String(vals[s.name] ?? '')}
              inputMode={s.type === 'string' ? 'text' : 'decimal'}
              autoComplete="off"
              spellCheck={false}
              className="font-mono"
              onChange={(e) => setVals({ ...vals, [s.name]: e.target.value })}
            />
          ),
        )}
        {save.error && !field ? <Alert>{errorText(t, save.error)}</Alert> : null}
        <div className="flex justify-end gap-s2">
          <Button variant="ghost" onClick={onClose}>
            {dataset.settings.length > 0 ? t('common.cancel') : t('datasets.settings.close')}
          </Button>
          {dataset.settings.length > 0 && (
            <Button type="submit" variant="primary" loading={save.isPending}>
              {t('common.save')}
            </Button>
          )}
        </div>
      </form>
    </Dialog>
  )
}
