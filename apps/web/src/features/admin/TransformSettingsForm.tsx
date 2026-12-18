import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { TextInput } from '@/ui/Field'
import { errorText } from '@/lib/errors'
import { Switch } from './Switch'
import { patchTransform } from './transformsApi'
import type { AdminTransform, SettingDecl, SettingValue } from './transformsApi'

const MAX_TTL = 30 * 24 * 3600

const asText = (v: SettingValue | null | undefined) => (v === null || v === undefined ? '' : String(v))

function intOrNull(raw: string, min: number, max: number): number | null | 'bad' {
  const s = raw.trim()
  if (s === '') return null
  const n = Number(s)
  return Number.isInteger(n) && n >= min && n <= max ? n : 'bad'
}

/** Ajustes globales de un transform: sus settings declarados, caché, timeout y cuotas. */
export function TransformSettingsForm({ tr, onDone }: { tr: AdminTransform; onDone: () => void }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const keys = Object.keys(tr.settings_schema)
  const [vals, setVals] = useState<Record<string, string | boolean>>(() =>
    Object.fromEntries(
      keys.map((k) => {
        const decl = tr.settings_schema[k] as SettingDecl
        const cur = tr.settings[k] ?? decl.default
        return [k, decl.type === 'boolean' ? cur === true : asText(cur)]
      }),
    ),
  )
  const [ttl, setTtl] = useState(asText(tr.cache_ttl))
  const [timeout, setTimeoutValue] = useState(asText(tr.timeout))
  const [daily, setDaily] = useState(asText(tr.user_daily_quota))
  const [monthly, setMonthly] = useState(asText(tr.user_monthly_quota))
  const [errs, setErrs] = useState<Record<string, string>>({})

  const save = useMutation({
    mutationFn: (body: Parameters<typeof patchTransform>[1]) => patchTransform(tr.id, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['admin-transforms'] })
      onDone()
    },
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const found: Record<string, string> = {}
    const settings: Record<string, SettingValue> = {}
    for (const k of keys) {
      const decl = tr.settings_schema[k] as SettingDecl
      const v = vals[k]
      if (decl.type === 'boolean') settings[k] = v === true
      else if (typeof v === 'string' && v.trim() !== '') {
        const n = Number(v)
        if (decl.type === 'string') settings[k] = v
        else if (Number.isNaN(n) || (decl.type === 'integer' && !Number.isInteger(n))) found[`s:${k}`] = t('admin.transforms.invalid_number')
        else settings[k] = n
      }
    }
    const cacheTtl = intOrNull(ttl, 0, MAX_TTL)
    const to = intOrNull(timeout, 1, 300)
    const d = intOrNull(daily, 1, 1_000_000)
    const m = intOrNull(monthly, 1, 1_000_000)
    if (cacheTtl === 'bad') found.ttl = t('admin.transforms.range', { min: 0, max: MAX_TTL })
    if (to === 'bad') found.timeout = t('admin.transforms.range', { min: 1, max: 300 })
    if (d === 'bad') found.daily = t('admin.transforms.range', { min: 1, max: '1000000' })
    if (m === 'bad') found.monthly = t('admin.transforms.range', { min: 1, max: '1000000' })
    setErrs(found)
    if (Object.keys(found).length > 0) return
    save.mutate({
      settings,
      cache_ttl: cacheTtl as number | null,
      timeout: to as number | null,
      user_daily_quota: d as number | null,
      user_monthly_quota: m as number | null,
    })
  }

  return (
    <form onSubmit={submit} noValidate aria-label={t('admin.transforms.settings_for', { name: tr.display_name })} className="grid gap-s3 sm:grid-cols-2">
      {keys.map((k) => {
        const decl = tr.settings_schema[k] as SettingDecl
        const v = vals[k]
        if (decl.type === 'boolean') {
          return (
            <div key={k} className="sm:col-span-2">
              <Switch label={k} checked={v === true} onChange={(c) => setVals({ ...vals, [k]: c })} />
            </div>
          )
        }
        return (
          <TextInput
            key={k}
            label={k}
            hint={decl.description}
            error={errs[`s:${k}`]}
            type={decl.type === 'string' ? 'text' : 'number'}
            step={decl.type === 'integer' ? 1 : 'any'}
            value={String(v ?? '')}
            onChange={(e) => setVals({ ...vals, [k]: e.target.value })}
          />
        )
      })}
      <TextInput
        label={t('admin.transforms.cache_ttl')}
        hint={t('admin.transforms.cache_ttl_hint', {
          value: tr.default_cache_ttl,
        })}
        error={errs.ttl}
        type="number"
        value={ttl}
        onChange={(e) => setTtl(e.target.value)}
      />
      <TextInput
        label={t('admin.transforms.timeout')}
        hint={t('admin.transforms.timeout_hint', { value: tr.default_timeout })}
        error={errs.timeout}
        type="number"
        value={timeout}
        onChange={(e) => setTimeoutValue(e.target.value)}
      />
      <TextInput label={t('admin.transforms.daily_quota')} hint={t('admin.transforms.quota_hint')} error={errs.daily} type="number" value={daily} onChange={(e) => setDaily(e.target.value)} />
      <TextInput label={t('admin.transforms.monthly_quota')} hint={t('admin.transforms.quota_hint')} error={errs.monthly} type="number" value={monthly} onChange={(e) => setMonthly(e.target.value)} />
      {save.error ? <Alert className="sm:col-span-2">{errorText(t, save.error)}</Alert> : null}
      <div className="flex gap-s2 sm:col-span-2">
        <Button type="submit" variant="primary" loading={save.isPending}>
          {t('admin.transforms.save')}
        </Button>
        <Button type="button" variant="ghost" onClick={onDone}>
          {t('admin.transforms.cancel')}
        </Button>
      </div>
    </form>
  )
}
