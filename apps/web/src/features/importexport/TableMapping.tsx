import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import type { EntityType } from '@/lib/catalog.generated'
import { listTemplates } from './api'
import { ColumnRow } from './ColumnRow'
import { LinksEditor } from './LinksEditor'
import {
  buildTableMapping,
  draftFromMapping,
  emptyDraft,
  findTemplate,
  validateDraft,
  type DraftIssue,
  type TableDraft,
} from './mapping'
import { PreviewTable } from './PreviewTable'
import { checkbox, ctl } from './styles'
import { TemplatesBar, TEMPLATES_KEY } from './TemplatesBar'
import type { ImportPreview, TableMapping as Mapping } from './types'

/** Asistente de mapeo de una tabla (CSV, TSV, TXT o XLSX): columnas → entidades, propiedades y enlaces. */
export function TableMapping({
  preview,
  types,
  busy,
  onSheet,
  onStart,
  children,
}: {
  preview: ImportPreview
  types: EntityType[]
  busy: boolean
  onSheet: (sheet: string) => void
  onStart: (m: Mapping) => void
  /** Acciones extra junto a «Importar» (p. ej. «Cancelar»). */
  children?: ReactNode
}) {
  const { t } = useTranslation()
  const width = preview.columns.length
  const [draft, setDraft] = useState<TableDraft>(() => emptyDraft(width))
  const [tried, setTried] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const proposed = useRef(false)

  // sin cabecera, la primera fila del fichero es de datos y las columnas pasan a llamarse «Columna n»
  const names = useMemo(
    () => (draft.header ? preview.columns : preview.columns.map((_, i) => t('importexport.map.column_n', { n: i + 1 }))),
    [draft.header, preview.columns, t],
  )
  const rows = useMemo(() => (draft.header ? preview.rows : [preview.columns, ...preview.rows]), [draft.header, preview.columns, preview.rows])
  const issues = useMemo(() => validateDraft(draft), [draft])

  // si hay una plantilla con exactamente estas columnas, se aplica sola (una vez)
  const templates = useQuery({ queryKey: TEMPLATES_KEY, queryFn: listTemplates })
  useEffect(() => {
    if (proposed.current || !templates.data) return
    proposed.current = true
    const found = findTemplate(templates.data, names)
    if (!found) return
    setDraft(draftFromMapping(found.mapping, width))
    setNote(t('importexport.tpl.applied', { name: found.name }))
  }, [templates.data, names, width, t])

  const entities = draft.columns.flatMap((c, index) => (c.role === 'entity' ? [{ index, name: names[index] ?? '' }] : []))
  const text = (i: DraftIssue): string => {
    const name = names[i.column ?? 0] ?? ''
    return t(`importexport.map.issue.${i.code}`, { name, n: (i.link ?? 0) + 1 })
  }
  const submit = () => {
    setTried(true)
    if (issues.length) return
    onStart(buildTableMapping(draft, preview.sheet))
  }

  return (
    <div className="flex flex-col gap-s4">
      <div className="flex flex-wrap items-end gap-x-s4 gap-y-s2">
        <label className="flex min-h-[44px] items-center gap-s2 text-14 pointer-fine:min-h-8">
          <input type="checkbox" className={checkbox} checked={draft.header} onChange={(e) => setDraft({ ...draft, header: e.target.checked })} />
          {t('importexport.map.header')}
        </label>
        {preview.sheets.length > 1 && (
          <label className="flex flex-col gap-s1 text-13 font-medium">
            {t('importexport.map.sheet')}
            <select value={preview.sheet ?? ''} onChange={(e) => onSheet(e.target.value)} className={ctl}>
              {preview.sheets.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      <TemplatesBar
        columns={names}
        valid={issues.length === 0}
        current={() => buildTableMapping(draft)}
        note={note}
        onApply={(tpl) => {
          setDraft(draftFromMapping(tpl.mapping, width))
          setNote(t('importexport.tpl.applied', { name: tpl.name }))
        }}
      />

      <section aria-labelledby="map-columns" className="flex flex-col gap-s2">
        <h3 id="map-columns" className="text-14 font-semibold">
          {t('importexport.map.columns')}
        </h3>
        <ul className="grid gap-s2 sm:grid-cols-2">
          {draft.columns.map((c, i) => (
            <ColumnRow
              key={i}
              index={i}
              name={names[i] ?? ''}
              sample={rows.find((r) => r[i])?.[i] ?? ''}
              draft={c}
              owners={entities}
              types={types}
              onChange={(next) => setDraft({ ...draft, columns: draft.columns.map((x, j) => (i === j ? next : x)) })}
            />
          ))}
        </ul>
      </section>

      <LinksEditor links={draft.links} entities={entities} onChange={(links) => setDraft({ ...draft, links })} />
      <PreviewTable names={names} rows={rows} />

      {tried && issues.length > 0 && (
        <Alert>
          <p className="font-medium">{t('importexport.map.issues')}</p>
          <ul className="list-disc pl-s4">
            {issues.map((i, k) => (
              <li key={k}>{text(i)}</li>
            ))}
          </ul>
        </Alert>
      )}
      <div className="flex flex-wrap gap-s2">
        <Button variant="primary" size="lg" loading={busy} onClick={submit}>
          {busy ? t('importexport.map.working') : t('importexport.map.start')}
        </Button>
        {children}
      </div>
    </div>
  )
}
