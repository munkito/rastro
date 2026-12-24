import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/ui/Button'
import { typeName } from '../../catalog'
import { useGraphStore } from '../../store'
import type { Entity } from '../../sync/types'
import { Section } from '../fields'
import { useEntityDetails } from './api'
import { evaluate, type EntityFact } from './facts'
import { FactValue } from './FactValue'
import { factOrigin, type FactOrigin } from './origin'

/**
 * Panel por tipo (F6c-01): lo que ya trajeron los transforms, según lo declaran los paquetes (`entity_details`).
 * Solo lee el grafo cargado y el catálogo: abrirlo no consulta ninguna fuente. `onConsult` abre el aviso de
 * «Consultar» con los transforms que traen ese dato.
 */
export function TypedDetail({ entity: e, onConsult }: { entity: Entity; onConsult?: (from: string[]) => void }) {
  const { t, i18n } = useTranslation()
  const engine = useGraphStore((s) => s.engine)
  const types = useGraphStore((s) => s.types)
  const select = useGraphStore((s) => s.select)
  const rev = useGraphStore((s) => s.rev)
  const details = useEntityDetails()
  const facts = details.data?.[e.type_id] ?? []
  const model = engine?.model

  const rows = useMemo(
    () => (model ? facts.map((f) => ({ f, r: evaluate(f, e, model, types), o: factOrigin(f, e, model, types) })) : []),
    // rev: el modelo es mutable; cada cambio del grafo sube `rev`
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [facts, e, model, types, rev],
  )
  const byType = useMemo(() => {
    const counts = new Map<string, number>()
    if (!model) return counts
    for (const lid of model.linkIdsOf(e.id)) {
      const l = model.links.get(lid)
      const other = l && model.entities.get(l.source_id === e.id ? l.target_id : l.source_id)
      if (other && other.id !== e.id) counts.set(other.type_id, (counts.get(other.type_id) ?? 0) + 1)
    }
    return counts
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [e.id, model, rev])
  const degree = [...byType.values()].reduce((a, b) => a + b, 0)
  const label = (f: EntityFact) => (i18n.language === 'en' ? f.label_en : f.label)
  const name = (id: string) => (types[id] ? typeName(types[id], i18n.language) : id)

  return (
    <>
      {facts.length > 0 && (
        <Section title={t('graph.typed.title')}>
          <dl className="grid grid-cols-[minmax(6rem,40%)_1fr] gap-x-s3 gap-y-s2 text-13">
            {rows.map(({ f, r, o }) => (
              <div key={`${f.package}.${f.id}`} className="contents">
                <dt className="break-words text-ink-2">{label(f)}</dt>
                <dd className="flex min-w-0 flex-wrap items-baseline gap-x-s2">
                  <FactValue fact={f} result={r} onPick={(id) => select([id])} />
                  {r.kind === 'empty' && onConsult && f.from.length > 0 && (
                    <Button
                      variant="ghost"
                      className="min-h-11 px-s2 text-13 pointer-fine:h-6 pointer-fine:min-h-0"
                      aria-label={t('graph.typed.consult_aria', { label: label(f) })}
                      onClick={() => onConsult(f.from)}
                    >
                      {t('graph.typed.consult_one')}
                    </Button>
                  )}
                  {o && <OriginLine origin={o} />}
                </dd>
              </div>
            ))}
          </dl>
        </Section>
      )}
      <Section title={t('graph.typed.connections')}>
        {degree === 0 ? (
          <p className="text-13 text-ink-2">{t('graph.typed.no_connections')}</p>
        ) : (
          <ul className="grid gap-s1 text-13">
            <li>{t('graph.typed.degree', { count: degree })}</li>
            {[...byType.entries()]
              .sort((a, b) => b[1] - a[1])
              .map(([ty, n]) => (
                <li key={ty} className="flex justify-between gap-s2">
                  <span>{name(ty)}</span>
                  <span className="tabular-nums text-ink-2">{n.toLocaleString(i18n.language)}</span>
                </li>
              ))}
          </ul>
        )}
      </Section>
    </>
  )
}

const MAX_ORIGIN = 4

/** De dónde sale el dato (F8-PLAN D6): la fuente y el transform, o «a mano o importado». */
function OriginLine({ origin }: { origin: FactOrigin }) {
  const { t } = useTranslation()
  if (origin.kind === 'manual') return <p className="basis-full text-12 text-ink-2">{t('graph.typed.origin_manual')}</p>
  const names = [...new Set(origin.items.map((c) => c.source ?? c.transform))]
  // una lista larga no llena el panel: las primeras y cuántas faltan (los ids de todos, en el `title`)
  const shown = names.length > MAX_ORIGIN ? [...names.slice(0, MAX_ORIGIN), `+${names.length - MAX_ORIGIN}`] : names
  return (
    <p className="basis-full break-words text-12 text-ink-2" title={origin.items.map((c) => c.transform).join(', ')}>
      {t('graph.typed.origin_sources', { list: shown.join(' · ') })}
    </p>
  )
}
