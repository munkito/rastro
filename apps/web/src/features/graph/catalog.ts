import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'
import type { CatalogResponse, EntityCategory, EntityType } from '@/lib/catalog.generated'

/** Colores de DESIGN_SYSTEM.md §2.3 (iguales en ambos temas; sigma necesita valores, no variables CSS). */
export const CATEGORY_COLORS: Record<EntityCategory, string> = {
  infrastructure: '#3b82f6',
  security: '#ef4444',
  personal: '#f59e0b',
  organization: '#8b5cf6',
  location: '#10b981',
  social: '#ec4899',
  finance: '#eab308',
  device: '#06b6d4',
}

export const UNKNOWN_COLOR = '#7d8796'

export const useCatalog = () =>
  useQuery({
    queryKey: ['catalog'],
    queryFn: () => api<CatalogResponse>('/catalog/entity-types'),
    staleTime: 10 * 60_000,
  })

export const typeName = (t: EntityType, lang: string) => (lang === 'en' ? t.display_name_en : t.display_name)

/** Quita el estado solo de la cuadrícula: icono blanco de trazo 1.75 sobre el disco de la categoría. */
export function whiteIcon(svg: string): string {
  const body = svg
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/currentColor/g, '#ffffff')
    .replace(/stroke-width="[^"]*"/, 'stroke-width="1.75"')
    .replace(/\swidth="[^"]*"/, ' width="64"')
    .replace(/\sheight="[^"]*"/, ' height="64"')
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(body.trim())}`
}

/** Descarga los iconos del catálogo (cacheados 24 h por el servidor). Un fallo deja ese tipo sin icono. */
export async function loadIcons(types: EntityType[]): Promise<Record<string, string>> {
  const out: Record<string, string> = {}
  await Promise.all(
    types.map(async (t) => {
      try {
        const r = await fetch(`/api/catalog/icons/${encodeURIComponent(t.icon)}.svg`, { credentials: 'include' })
        if (r.ok) out[t.id] = whiteIcon(await r.text())
      } catch {
        /* sin icono: se ve el disco de color */
      }
    }),
  )
  return out
}
