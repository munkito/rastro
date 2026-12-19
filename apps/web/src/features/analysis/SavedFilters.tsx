import { Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import { SelectInput, TextInput } from '@/ui/Field'
import type { Draft } from './filterDraft'
import { deleteFilter, MAX_FILTER_NAME, MAX_FILTERS, restoreFilter, saveFilter, useSavedFilters } from './savedFilters'
import type { SavedFilter } from './savedFilters'

/**
 * Elegir un filtro guardado (rellena el diálogo) o borrarlo. Borrar no pregunta (ya estamos dentro de un diálogo):
 * deja «Deshacer» con el foco, que es más rápido y no apila diálogos.
 */
export function SavedFilterPicker({ onLoad }: { onLoad: (d: Draft) => void }) {
  const { t } = useTranslation()
  const list = useSavedFilters((s) => s.list)
  const [name, setName] = useState('')
  const [undo, setUndo] = useState<{ f: SavedFilter; index: number } | null>(null)
  const undoRef = useRef<HTMLButtonElement>(null)
  const selectRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (undo) undoRef.current?.focus()
  }, [undo])
  if (!list.length && !undo) return null
  const cur = list.find((f) => f.name === name)
  return (
    <div className="grid gap-s1">
      <div ref={selectRef} className="flex items-end gap-s2">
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
            if (!cur) return
            setUndo({ f: cur, index: list.indexOf(cur) })
            deleteFilter(name)
            setName('')
          }}
        >
          <Trash2 size={16} strokeWidth={1.75} aria-hidden />
        </Button>
      </div>
      <p role="status" className="flex min-h-0 items-center gap-s2 text-13 text-ink-2 empty:hidden">
        {undo && (
          <>
            <span>{t('analysis.filter.deleted', { name: undo.f.name })}</span>
            <Button
              ref={undoRef}
              variant="ghost"
              onClick={() => {
                restoreFilter(undo.f, undo.index)
                setName(undo.f.name)
                setUndo(null)
                // el foco vuelve al selector, ya con el filtro recuperado
                requestAnimationFrame(() => selectRef.current?.querySelector('select')?.focus())
              }}
            >
              {t('common.undo')}
            </Button>
          </>
        )}
      </p>
    </div>
  )
}

/** Guardar las condiciones de ahora con un nombre (si existe, se sustituye). */
export function SaveFilterRow({ draft }: { draft: Draft }) {
  const { t } = useTranslation()
  const [name, setName] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const full = useSavedFilters((s) => s.list.length >= MAX_FILTERS && !s.list.some((f) => f.name === name.trim()))
  const save = () => {
    const n = name.trim()
    const existed = useSavedFilters.getState().list.some((f) => f.name === n)
    if (n && saveFilter(name, draft)) setMsg(t(existed ? 'analysis.filter.replaced_ok' : 'analysis.filter.saved_ok', { name: n }))
  }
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
                save()
              }
            }}
          />
        </div>
        <Button disabled={!name.trim() || full} onClick={save}>
          {t('analysis.filter.save')}
        </Button>
      </div>
      <p role="status" className="text-13 text-ink-2">
        {full ? t('analysis.filter.saved_full', { max: MAX_FILTERS }) : msg}
      </p>
    </div>
  )
}
