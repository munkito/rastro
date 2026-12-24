import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '@/lib/api'

interface About {
  name: string
  version: string
  license: string
  source_url: string
}

const HTTP = /^https?:\/\/[^\s/]+/i

/**
 * Pie con la licencia y el enlace al código fuente de la versión que corre (AGPL-3.0, sección 13; F8-09).
 * Sale también sin sesión (en el login). Si `/api/about` falla, queda la licencia.
 */
export function SourceLink({ className = '' }: { className?: string }) {
  const { t } = useTranslation()
  const about = useQuery({ queryKey: ['about'], queryFn: () => api<About>('/about'), staleTime: Infinity, retry: false })
  const url = about.data?.source_url
  return (
    <footer className={`text-center text-12 text-ink-2 ${className}`}>
      {t('about.license')}
      {url && HTTP.test(url) && (
        <>
          {' · '}
          <a className="inline-flex min-h-11 items-center underline underline-offset-2 hover:text-ink" href={url} target="_blank" rel="noopener noreferrer">
            {t('about.source')}
          </a>
        </>
      )}
    </footer>
  )
}
