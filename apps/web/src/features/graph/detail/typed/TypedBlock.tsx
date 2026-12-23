import { Search } from 'lucide-react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import { useGraphStore } from '../../store'
import type { Entity } from '../../sync/types'
import { useEntityDetails } from './api'
import { ConsultDialog } from './ConsultDialog'
import { TypedDetail } from './TypedDetail'

/** Panel por tipo con «Consultar esta entidad» (todos sus datos) y «Consultar» de un dato suelto (F6c-02). */
export function TypedBlock({ entity: e }: { entity: Entity }) {
  const { t } = useTranslation()
  const readOnly = useGraphStore((s) => s.readOnly)
  const details = useEntityDetails()
  const [from, setFrom] = useState<string[] | null>(null)
  const all = [...new Set((details.data?.[e.type_id] ?? []).flatMap((f) => f.from))]
  return (
    <>
      {!readOnly && all.length > 0 && (
        <Button className="self-start" onClick={() => setFrom(all)}>
          <Search size={16} strokeWidth={1.75} aria-hidden />
          {t('graph.consult.button')}
        </Button>
      )}
      <TypedDetail entity={e} onConsult={readOnly ? undefined : setFrom} />
      {from !== null && <ConsultDialog entity={e} from={from} onClose={() => setFrom(null)} />}
    </>
  )
}
