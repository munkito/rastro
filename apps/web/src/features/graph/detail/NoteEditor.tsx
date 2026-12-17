import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import { Markdown } from './Markdown'
import { useDraft } from './useDraft'

export const MAX_NOTE = 100_000

/** Nota de la entidad: se ve renderizada y se edita como markdown (F1-14). Guardar crea un solo cambio. */
export function NoteEditor({ note, disabled, onSave }: { note: string; disabled: boolean; onSave: (v: string) => void }) {
  const { t } = useTranslation()
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useDraft(note)
  const id = 'detail-note'
  if (!editing) {
    return (
      <div className="grid gap-s2">
        {note.trim() ? <Markdown>{note}</Markdown> : <p className="text-ink-2">{t('graph.detail.note_empty')}</p>}
        {!disabled && (
          <Button variant="secondary" className="self-start" onClick={() => setEditing(true)}>
            {t('graph.detail.note_edit')}
          </Button>
        )}
      </div>
    )
  }
  const over = draft.length > MAX_NOTE
  return (
    <div className="grid gap-s2">
      <label htmlFor={id} className="sr-only">
        {t('graph.detail.note')}
      </label>
      <textarea
        id={id}
        value={draft}
        rows={6}
        autoFocus
        aria-invalid={over || undefined}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          e.stopPropagation()
          if (e.key === 'Escape') {
            setDraft(note)
            setEditing(false)
          }
        }}
        className="w-full rounded-sm border border-line-strong bg-panel px-s2 py-s1 font-mono text-13 text-ink"
      />
      <p className={over ? 'text-13 text-err' : 'text-12 text-ink-2'}>{t('graph.detail.note_count', { count: draft.length, max: MAX_NOTE })}</p>
      <div className="flex gap-s2">
        <Button
          variant="primary"
          disabled={over}
          onClick={() => {
            if (draft !== note) onSave(draft)
            setEditing(false)
          }}
        >
          {t('common.save')}
        </Button>
        <Button
          onClick={() => {
            setDraft(note)
            setEditing(false)
          }}
        >
          {t('common.cancel')}
        </Button>
      </div>
    </div>
  )
}
