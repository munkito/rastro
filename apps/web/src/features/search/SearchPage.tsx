import { useEffect, useId, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Search } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { TextInput } from '@/ui/Field'
import { Page, Panel } from '@/ui/Page'
import { useCatalog } from '@/features/graph/catalog'
import { groupHits, QUERY_MAX, QUERY_MIN, searchAll } from './api'

/**
 * Búsqueda global (F3b-02): un valor en todos los casos abiertos de los que el usuario es miembro. Se busca al enviar,
 * no al teclear, porque cada búsqueda se audita y hay un límite de 30 por minuto.
 */
export function SearchPage() {
  const { t, i18n } = useTranslation()
  const [params, setParams] = useSearchParams()
  const q = (params.get('q') ?? '').trim()
  const [text, setText] = useState(q)
  // Atrás y Adelante cambian la URL: el campo la sigue
  useEffect(() => setText(q), [q])
  const cat = useCatalog()
  const typeName = (id: string) => {
    const ty = cat.data?.types.find((x) => x.id === id)
    return ty ? (i18n.language.startsWith('en') ? ty.display_name_en : ty.display_name) : id
  }
  const valid = q.length >= QUERY_MIN && q.length <= QUERY_MAX
  const res = useQuery({ queryKey: ['search', q], queryFn: () => searchAll(q), enabled: valid, retry: false, staleTime: 0, gcTime: 30_000 })
  const clean = text.trim()
  const tooShort = clean.length > 0 && clean.length < QUERY_MIN
  const limited = res.error instanceof ApiError && res.error.status === 429
  const groups = res.data ? groupHits(res.data.results) : []
  const hintId = useId()

  return (
    <Page title={t('search.title')}>
      <Panel>
        <form
          role="search"
          className="grid gap-s2 p-s4"
          onSubmit={(e) => {
            e.preventDefault()
            if (clean.length < QUERY_MIN) return
            // la misma búsqueda otra vez (p. ej. tras esperar a un 429) vuelve a preguntar
            if (clean === q) void res.refetch()
            else setParams({ q: clean })
          }}
        >
          <div className="flex flex-wrap items-end gap-s3">
            <div className="min-w-0 flex-1 basis-64">
              <TextInput
                label={t('search.label')}
                aria-describedby={hintId}
                error={tooShort ? t('search.too_short', { min: QUERY_MIN }) : undefined}
                type="search"
                value={text}
                maxLength={QUERY_MAX}
                autoFocus={!q}
                onChange={(e) => setText(e.target.value)}
              />
            </div>
            <Button
              variant="primary"
              type="submit"
              className="w-full sm:w-auto"
              disabled={clean.length < QUERY_MIN}
              loading={res.isFetching}
            >
              <Search size={16} strokeWidth={1.75} aria-hidden />
              {t('search.submit')}
            </Button>
          </div>
          <p id={hintId} className="text-13 text-ink-2">
            {t('search.hint', { min: QUERY_MIN })}
          </p>
        </form>
      </Panel>
      {limited && <Alert>{t('search.rate_limited')}</Alert>}
      {res.isError && !limited && <Alert>{errorText(t, res.error)}</Alert>}
      <div aria-live="polite" aria-busy={res.isFetching}>
        {res.isFetching && <p className="mb-s3 text-14 text-ink-2">{t('search.busy')}</p>}
        {!res.isFetching && res.data && res.data.results.length === 0 && (
          <div className="grid gap-s1 text-ink-2">
            <p>{t('search.empty', { q })}</p>
            <p className="text-13">{t('search.empty_hint')}</p>
          </div>
        )}
        {!res.isFetching && res.data && res.data.results.length > 0 && (
          <p className="mb-s3 text-14 text-ink-2">
            {t('search.count', { count: res.data.results.length })} {t('search.order')}
            {res.data.truncated && ` ${t('search.truncated')}`}
          </p>
        )}
      </div>
      {groups.map((g) => (
        <Panel key={g.key} title={`${g.case_name} · ${g.graph_name}`}>
          <ul className="divide-y divide-line">
            {g.hits.map((h) => (
              <li key={h.entity_id}>
                <Link
                  aria-label={t('search.result_label', {
                    value: h.value,
                    type: typeName(h.type_id),
                    case: g.case_name,
                    graph: g.graph_name,
                  })}
                  to={`/cases/${g.case_id}/graphs/${g.graph_id}?entity=${encodeURIComponent(h.entity_id)}`}
                  className="flex min-h-[44px] flex-wrap items-center justify-between gap-x-s3 px-s3 py-s2 hover:bg-panel-2 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
                >
                  <span className="min-w-0 break-all font-mono text-14 text-ink">
                    <Marked text={h.value} q={q} />
                  </span>
                  <span className="text-13 text-ink-2">{typeName(h.type_id)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </Panel>
      ))}
    </Page>
  )
}

/** Resalta (sin depender solo del color: va subrayado) la primera coincidencia literal, sin distinguir mayúsculas. */
function Marked({ text, q }: { text: string; q: string }) {
  const i = q ? text.toLowerCase().indexOf(q.toLowerCase()) : -1
  if (i < 0) return <>{text}</>
  return (
    <>
      {text.slice(0, i)}
      <mark className="bg-transparent font-semibold text-ink underline decoration-warn decoration-2 underline-offset-2">{text.slice(i, i + q.length)}</mark>
      {text.slice(i + q.length)}
    </>
  )
}
