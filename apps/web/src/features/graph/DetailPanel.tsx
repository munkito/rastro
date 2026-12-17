import { useTranslation } from 'react-i18next'
import { typeName } from './catalog'
import { useGraphStore } from './store'

/** Detalle mínimo (B3): tipo y valor de la entidad seleccionada. B4 lo amplía con propiedades y procedencia. */
export function DetailPanel() {
  const { t, i18n } = useTranslation()
  const selection = useGraphStore((s) => s.selection)
  const engine = useGraphStore((s) => s.engine)
  const types = useGraphStore((s) => s.types)
  useGraphStore((s) => s.entityCount + s.pending)
  const one = selection.length === 1 ? engine?.model.entities.get(selection[0]!) : undefined
  const ty = one ? types[one.type_id] : undefined
  return (
    <section aria-label={t('graph.detail.title')} className="flex h-full min-h-0 flex-col">
      <h2 className="border-b border-line bg-panel-2 px-s3 py-s2 text-14 font-semibold">{t('graph.detail.title')}</h2>
      <div className="min-h-0 flex-1 overflow-y-auto p-s3">
        {selection.length === 0 && <p className="text-ink-2">{t('graph.detail.empty')}</p>}
        {selection.length > 1 && <p>{t('graph.detail.many', { count: selection.length })}</p>}
        {one && (
          <dl className="grid gap-s3">
            <div>
              <dt className="text-13 text-ink-2">{t('graph.detail.type')}</dt>
              <dd>{ty ? typeName(ty, i18n.language) : one.type_id}</dd>
            </div>
            <div>
              <dt className="text-13 text-ink-2">{t('graph.detail.value')}</dt>
              <dd className="break-all font-mono">{one.value}</dd>
            </div>
            {one.pinned && <p className="text-13 text-ink-2">{t('graph.detail.pinned')}</p>}
            {one.provisional && <p className="text-13 text-warn">{t('graph.detail.provisional')}</p>}
          </dl>
        )}
      </div>
    </section>
  )
}
