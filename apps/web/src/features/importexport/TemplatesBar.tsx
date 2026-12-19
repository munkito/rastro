import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { errorText } from '@/lib/errors'
import { deleteTemplate, listTemplates, saveTemplate } from './api'
import { ctl } from './styles'
import type { ImportTemplate, TableMapping } from './types'

export const TEMPLATES_KEY = ['import-templates'] as const

/** Plantillas de mapeo del usuario: aplicar, guardar la actual con un nombre y borrar. */
export function TemplatesBar({
  columns,
  current,
  valid,
  onApply,
  note,
}: {
  /** Nombres de las columnas tal como se ven (la plantilla se propone si coinciden exactamente). */
  columns: string[]
  /** El mapeo actual, para guardarlo; se pide al guardar. */
  current: () => TableMapping
  valid: boolean
  onApply: (t: ImportTemplate) => void
  note: string | null
}) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const q = useQuery({ queryKey: TEMPLATES_KEY, queryFn: listTemplates })
  const [picked, setPicked] = useState('')
  const [name, setName] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const refresh = () => qc.invalidateQueries({ queryKey: TEMPLATES_KEY })
  const save = useMutation({
    mutationFn: () => saveTemplate({ name: name.trim(), columns, mapping: current() }),
    onSuccess: (r) => {
      setMsg(t('importexport.tpl.saved', { name: r.name }))
      setName('')
      void refresh()
    },
  })
  const del = useMutation({
    mutationFn: (id: string) => deleteTemplate(id),
    onSuccess: () => {
      setPicked('')
      setMsg(t('importexport.tpl.deleted'))
      void refresh()
    },
  })
  const list = q.data ?? []
  const chosen = list.find((x) => x.id === picked)
  return (
    <section aria-labelledby="map-templates" className="flex flex-col gap-s2 rounded-md border border-line p-s2">
      <h3 id="map-templates" className="text-14 font-semibold">
        {t('importexport.tpl.title')}
      </h3>
      {(note || msg) && (
        <p role="status" className="text-13 text-ink-2">
          {msg ?? note}
        </p>
      )}
      {list.length === 0 ? (
        <p className="text-13 text-ink-2">{t('importexport.tpl.none')}</p>
      ) : (
        <div className="flex flex-wrap items-center gap-s2">
          <select aria-label={t('importexport.tpl.select')} value={picked} onChange={(e) => setPicked(e.target.value)} className={`${ctl} flex-1 basis-48`}>
            <option value="">{t('importexport.tpl.choose')}</option>
            {list.map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
          </select>
          <Button
            disabled={!chosen}
            onClick={() => {
              if (!chosen) return
              setMsg(null)
              onApply(chosen)
            }}
          >
            {t('importexport.tpl.apply')}
          </Button>
          <Button variant="ghost" disabled={!chosen} loading={del.isPending} aria-label={t('importexport.tpl.delete')} onClick={() => chosen && del.mutate(chosen.id)}>
            <Trash2 size={16} strokeWidth={1.75} aria-hidden />
          </Button>
        </div>
      )}
      <form
        className="flex flex-wrap items-center gap-s2"
        onSubmit={(e) => {
          e.preventDefault()
          if (!name.trim()) return
          if (!valid) return setMsg(t('importexport.tpl.needs_valid'))
          setMsg(null)
          save.mutate()
        }}
      >
        <input aria-label={t('importexport.tpl.name')} placeholder={t('importexport.tpl.name')} value={name} maxLength={100} onChange={(e) => setName(e.target.value)} className={`${ctl} flex-1 basis-48`} />
        <Button type="submit" loading={save.isPending} disabled={!name.trim()}>
          {t('importexport.tpl.save')}
        </Button>
      </form>
      {(save.error || del.error || q.error) && <Alert>{errorText(t, save.error ?? del.error ?? q.error)}</Alert>}
    </section>
  )
}
