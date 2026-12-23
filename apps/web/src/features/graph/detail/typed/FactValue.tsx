import { useTranslation } from 'react-i18next'
import type { EntityFact, FactResult } from './facts'

const SAFE_URL = /^https?:\/\//i

/** Pinta el valor de un dato según su `format`; el texto de las fuentes va siempre como texto, nunca como HTML. */
export function FactValue({ fact, result, onPick }: { fact: EntityFact; result: FactResult; onPick: (id: string) => void }) {
  const { t, i18n } = useTranslation()
  const date = (v: unknown) => {
    const s = String(v)
    const ms = Date.parse(s)
    return Number.isNaN(ms) ? s : new Date(ms).toLocaleDateString(i18n.language, { timeZone: 'UTC' })
  }
  const scalar = (v: unknown): string => {
    if (Array.isArray(v)) return v.map(scalar).join(', ')
    if (fact.format === 'bool' || typeof v === 'boolean') return v === true || v === 'true' ? t('graph.typed.yes') : t('graph.typed.no')
    if (fact.format === 'date') return date(v)
    if (fact.format === 'number' && typeof v === 'number') return v.toLocaleString(i18n.language)
    return typeof v === 'object' && v !== null ? JSON.stringify(v) : String(v)
  }
  switch (result.kind) {
    case 'empty':
      return <span className="text-ink-2">{t('graph.typed.no_data')}</span>
    case 'range':
      return <span>{result.min === result.max ? date(result.min) : t('graph.typed.range', { min: date(result.min), max: date(result.max) })}</span>
    case 'list':
      return (
        <span className="flex flex-wrap gap-x-s2 gap-y-s1">
          {result.items.map((it) => (
            <button
              key={it.id}
              type="button"
              className="break-all text-left font-mono text-13 text-accent underline-offset-2 hover:underline"
              onClick={() => onPick(it.id)}
            >
              {it.value}
            </button>
          ))}
          {result.more > 0 && <span className="text-ink-2">{t('graph.typed.more', { count: result.more })}</span>}
        </span>
      )
    case 'value': {
      const text = scalar(result.value)
      if (fact.format === 'url' && SAFE_URL.test(text))
        return (
          <a href={text} target="_blank" rel="noopener noreferrer nofollow" className="break-all text-accent underline">
            {text}
          </a>
        )
      return <span className="break-words">{text}</span>
    }
  }
}
