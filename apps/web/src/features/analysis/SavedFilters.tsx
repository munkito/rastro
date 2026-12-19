import { Trash2 } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import { SelectInput, TextInput } from '@/ui/Field'
import type { Draft } from './filterDraft'
import { deleteFilter, MAX_FILTER_NAME, MAX_FILTERS, saveFilter, useSavedFilters } from './savedFilters'

/** Elegir un filtro guardado (rellena el diálogo) o borrarlo. */
export function SavedFilterPicker({ onLoad }: { onLoad: (d: Draft) => void }) {
  const { t } = useTranslation()
  const list = useSavedFilters((s) => s.list)
  const [name, setName] = useState('')
  if (!list.length) return null
  const cur = list.find((f) => f.name === name)
  return (
    <div className="flex items-end gap-s2">
      <div className="min-w-0 flex-1">
        <SelectInput
          label={t('analysis.filter.saved')}
          value={cur ? name : ''}
          onChange={(e) => {
            setName(e.target.value)
            const f = list.find((x) => x.name === e.target.value)
            if (f) onLoad(f.draft)
          }}
        >
          <option value="">{t('analysis.filter.saved_none')}</option>
          {list.map((f) => (
            <option key={f.name} value={f.name}>
              {f.name}
            </option>
          ))}
        </SelectInput>
      </div>
      <Button
        variant="ghost"
        disabled={!cur}
        aria-label={t('analysis.filter.saved_delete', { name })}
        title={t('analysis.filter.saved_delete', { name })}
        onClick={() => {
          deleteFilter(name)
          setName('')
        }}
      >
        <Trash2 size={16} strokeWidth={1.75} aria-hidden />
      </Button>
    </div>
  )
}

/** Guardar las condiciones de ahora con un nombre (si existe, se sustituye). */
export function SaveFilterRow({ draft }: { draft: Draft }) {
  const { t } = useTranslation()
  const [name, setName] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const full = useSavedFilters((s) => s.list.length >= MAX_FILTERS && !s.list.some((f) => f.name === name.trim()))
  return (
    <div className="grid gap-s1">
      <div className="flex items-end gap-s2">
        <div className="min-w-0 flex-1">
          <TextInput
            label={t('analysis.filter.save_name')}
            value={name}
            maxLength={MAX_FILTER_NAME}
            onChange={(e) => {
              setMsg(null)
              setName(e.target.value)
            }}
            onKeyDown={(e) => {
              // Intro aquí guarda; no aplica el filtro del formulario
              if (e.key === 'Enter') {
                e.preventDefault()
                if (name.trim() && saveFilter(name, draft)) setMsg(t('analysis.filter.saved_ok', { name: name.trim() }))
              }
            }}
          />
        </div>
        <Button
          disabled={!name.trim() || full}
          onClick={() => {
            if (saveFilter(name, draft)) setMsg(t('analysis.filter.saved_ok', { name: name.trim() }))
          }}
        >
          {t('analysis.filter.save')}
        </Button>
      </div>
      <p role="status" className="text-13 text-ink-2">
        {full ? t('analysis.filter.saved_full', { max: MAX_FILTERS }) : msg}
      </p>
    </div>
  )
}
