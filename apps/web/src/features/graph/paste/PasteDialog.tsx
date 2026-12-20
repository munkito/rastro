import { useDeferredValue, useMemo, useState } from 'react'
import { TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { typeName } from '../catalog'
import { skippedSummary } from '../counts'
import { useGraphStore } from '../store'
import { usePasteParse } from './usePasteParse'

/**
 * «Pegar entidades» (F1-07): un cuadro de texto con vista previa del tipo detectado. Es la
 * alternativa a Ctrl+V sobre el lienzo, útil cuando no hay foco en él o el navegador bloquea el portapapeles.
 */
export function PasteDialog({ open, onClose, center }: { open: boolean; onClose: () => void; center: () => { x: number; y: number } }) {
  const { t, i18n } = useTranslation()
  const [text, setText] = useState('')
  const deferred = useDeferredValue(text)
  const detectors = useGraphStore((s) => s.detectors)
  const hasPhrase = useGraphStore((s) => s.hasPhrase)
  const types = useGraphStore((s) => s.types)
  const { r, pending, degraded } = usePasteParse(deferred, detectors, hasPhrase)
  const byType = useMemo(() => {
    const m = new Map<string, number>()
    for (const it of r.items) m.set(it.typeId, (m.get(it.typeId) ?? 0) + 1)
    return [...m].sort((a, b) => b[1] - a[1])
  }, [r])
  const close = () => {
    setText('')
    onClose()
  }
  const go = () => {
    void useGraphStore.getState().pasteText(text, center()).catch(() => undefined)
    close()
  }
  return (
    <Dialog open={open} title={t('graph.paste.title')} onClose={close}>
      <div className="grid gap-s3">
        <p className="text-14 text-ink-2">{t('graph.paste.help')}</p>
        <label htmlFor="paste-text" className="sr-only">
          {t('graph.paste.label')}
        </label>
        <textarea
          id="paste-text"
          value={text}
          rows={8}
          onChange={(e) => setText(e.target.value)}
          placeholder={t('graph.paste.placeholder')}
          spellCheck={false}
          className="w-full rounded-sm border border-line-strong bg-panel px-s2 py-s1 font-mono text-14 text-ink"
        />
        <div aria-live="polite" className="min-h-10 text-13">
          {deferred.trim() && pending && <p className="text-ink-2">{t('graph.paste.analyzing')}</p>}
          {deferred.trim() && !pending && (
            <>
              <p className="font-medium">{t('graph.paste.preview', { count: r.items.length })}</p>
              <ul className="mt-s1 flex flex-wrap gap-x-s3 text-ink-2">
                {byType.slice(0, 8).map(([id, n]) => (
                  <li key={id}>
                    {types[id] ? typeName(types[id]!, i18n.language) : id}: <span className="font-mono">{n.toLocaleString(i18n.language)}</span>
                  </li>
                ))}
              </ul>
              {degraded && (
                <p className="flex items-start gap-s1 text-warn">
                  <TriangleAlert size={16} strokeWidth={1.75} className="mt-0.5 shrink-0" aria-hidden />
                  {t('graph.notice.detect_skipped')}
                </p>
              )}
              {(r.ignored > 0 || r.duplicates > 0) && <p className="text-ink-2">{skippedSummary(t, r.ignored, r.duplicates)}.</p>}
            </>
          )}
        </div>
        <div className="flex justify-end gap-s2">
          <Button onClick={close}>{t('common.cancel')}</Button>
          <Button variant="primary" disabled={pending || r.items.length === 0 || deferred !== text} onClick={go}>
            {t('graph.paste.create', { count: r.items.length })}
          </Button>
        </div>
      </div>
    </Dialog>
  )
}
