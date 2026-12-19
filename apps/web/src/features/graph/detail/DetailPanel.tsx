import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useGraphStore } from '../store'
import { EntityDetail } from './EntityDetail'
import { LinkDetail } from './LinkDetail'
import { CollectionList } from '../../collections/CollectionList'
import { MultiSummary } from './MultiSummary'

/**
 * Panel de detalle (F1-14): una entidad, un enlace o el resumen de una selección múltiple.
 * El `<aside>` que lo contiene lleva el nombre; el contenido se vuelve a montar al cambiar de elemento (`key`) para que
 * ningún borrador pase de una entidad a otra.
 */
export function DetailPanel({ onClose }: { onClose?: () => void }) {
  const { t } = useTranslation()
  const selection = useGraphStore((s) => s.selection)
  const linkSel = useGraphStore((s) => s.linkSel)
  const engine = useGraphStore((s) => s.engine)
  useGraphStore((s) => s.rev)
  const total = selection.length + linkSel.length
  const oneEntity = selection.length === 1 && total === 1 ? engine?.model.entities.get(selection[0]!) : undefined
  const oneLink = linkSel.length === 1 && total === 1 ? engine?.model.links.get(linkSel[0]!) : undefined
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-between gap-s2 border-b border-line bg-panel-2 px-s3 py-s2">
        <h2 className="text-14 font-semibold">{t('graph.detail.title')}</h2>
        {onClose && (
          <button
            type="button"
            aria-label={t('graph.detail.close')}
            title={t('graph.detail.close')}
            onClick={onClose}
            className="-my-s2 inline-flex size-11 items-center justify-center rounded-md hover:bg-panel min-[1200px]:hidden"
          >
            <X size={16} strokeWidth={1.75} aria-hidden />
          </button>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-s3">
        {total === 0 && <p className="text-ink-2">{t('graph.detail.empty')}</p>}
        {total === 0 && <CollectionList />}
        {oneEntity && <EntityDetail key={oneEntity.id} entity={oneEntity} />}
        {oneLink && <LinkDetail key={oneLink.id} link={oneLink} />}
        {total > 1 && <MultiSummary />}
      </div>
    </div>
  )
}
