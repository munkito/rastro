import { Copy } from 'lucide-react'
import { useTranslation } from 'react-i18next'

/** Una aportación a la procedencia (tabla `provenance`). En F1 casi siempre estará vacía. */
export interface ProvenanceItem {
  transform_id?: string
  transform_version?: string
  executed_at?: string
  executed_by?: string
  source_name?: string
  source_url?: string
  raw_response_sha256?: string
}

/** Nombre del algoritmo: no se traduce. */
const HASH_LABEL = 'SHA-256'
const asItem = (x: unknown): ProvenanceItem => (x && typeof x === 'object' ? (x as ProvenanceItem) : {})
const isHttp = (u: string | undefined) => Boolean(u && /^https?:\/\//i.test(u))

/** Tarjetas de procedencia de DESIGN_SYSTEM §7: transform y versión, fuente, fecha, usuario y SHA-256. */
export function Provenance({ items, kind = 'entity' }: { items: unknown[] | undefined; kind?: 'entity' | 'link' }) {
  const { t, i18n } = useTranslation()
  const list = (items ?? []).map(asItem)
  if (!list.length) return <p className="text-ink-2">{t(kind === 'link' ? 'graph.provenance.empty_link' : 'graph.provenance.empty')}</p>
  const fmt = (d: string) => {
    const x = new Date(d)
    return Number.isNaN(x.getTime()) ? d : x.toLocaleString(i18n.language)
  }
  return (
    <ul className="grid gap-s2">
      {list.map((p, i) => (
        <li key={i} className="grid gap-s1 rounded-md border border-line p-s2 text-13">
          <p className="font-medium">
            <span className="font-mono">{p.transform_id ?? t('graph.provenance.manual')}</span>
            {p.transform_version && <span className="font-mono text-ink-2"> @{p.transform_version}</span>}
          </p>
          {p.source_name && (
            <p>
              <span className="text-ink-2">{t('graph.provenance.source')}: </span>
              {isHttp(p.source_url) ? (
                <a href={p.source_url} target="_blank" rel="noopener noreferrer nofollow" className="text-accent underline">
                  {p.source_name}
                </a>
              ) : (
                p.source_name
              )}
            </p>
          )}
          {p.executed_at && (
            <p>
              <span className="text-ink-2">{t('graph.provenance.date')}: </span>
              {fmt(p.executed_at)}
            </p>
          )}
          {p.executed_by && (
            <p>
              <span className="text-ink-2">{t('graph.provenance.author')}: </span>
              {p.executed_by}
            </p>
          )}
          {p.raw_response_sha256 && (
            <p className="flex items-center gap-s1">
              <span className="text-ink-2">{HASH_LABEL}: </span>
              <span className="font-mono" title={p.raw_response_sha256}>
                {p.raw_response_sha256.slice(0, 12)}…
              </span>
              <button
                type="button"
                aria-label={t('graph.provenance.copy')}
                title={t('graph.provenance.copy')}
                onClick={() => void navigator.clipboard?.writeText(p.raw_response_sha256!)}
                className="inline-flex size-11 items-center justify-center rounded-md hover:bg-panel-2 pointer-fine:size-8"
              >
                <Copy size={16} strokeWidth={1.75} aria-hidden />
              </button>
            </p>
          )}
        </li>
      ))}
    </ul>
  )
}
