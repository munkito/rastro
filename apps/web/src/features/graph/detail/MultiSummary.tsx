import { Pin, PinOff, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import { countSummary } from '../counts'
import { useGraphStore } from '../store'
import { BookmarkPicker, WeightField } from './BookmarkWeight'
import { Section } from './fields'

/** Varias entidades o enlaces seleccionados: recuento y acciones comunes (bookmark, peso, fijar, borrar). */
export function MultiSummary() {
  const { t } = useTranslation()
  const sel = useGraphStore((s) => s.selection)
  const linkSel = useGraphStore((s) => s.linkSel)
  const model = useGraphStore((s) => s.engine?.model)
  const readOnly = useGraphStore((s) => s.readOnly)
  const { patchEntities, togglePin, deleteSelection } = useGraphStore.getState()
  const ents = sel.map((id) => model?.entities.get(id)).filter((e) => e !== undefined)
  const same = <T,>(f: (e: (typeof ents)[number]) => T): T | undefined =>
    ents.length && ents.every((e) => f(e) === f(ents[0]!)) ? f(ents[0]!) : undefined
  const allPinned = ents.length > 0 && ents.every((e) => e.pinned)
  const bookmark = same((e) => e.bookmark)
  return (
    <div className="grid gap-s3">
      <p className="font-medium">{countSummary(t, sel.length, linkSel.length)}</p>
      {ents.length > 0 && (
        <Section title={t('graph.detail.common')}>
          <BookmarkPicker value={bookmark} disabled={readOnly} onChange={(b) => patchEntities(sel, { bookmark: b })} />
          <WeightField value={same((e) => e.weight)} disabled={readOnly} onChange={(w) => patchEntities(sel, { weight: w })} />
          <Button className="self-start" disabled={readOnly} onClick={togglePin}>
            {allPinned ? <PinOff size={16} strokeWidth={1.75} aria-hidden /> : <Pin size={16} strokeWidth={1.75} aria-hidden />}
            {allPinned ? t('graph.toolbar.unpin') : t('graph.toolbar.pin')}
          </Button>
        </Section>
      )}
      <Button variant="danger" className="self-start" disabled={readOnly} onClick={deleteSelection}>
        <Trash2 size={16} strokeWidth={1.75} aria-hidden />
        {t('graph.detail.delete', { summary: countSummary(t, sel.length, linkSel.length) })}
      </Button>
    </div>
  )
}
