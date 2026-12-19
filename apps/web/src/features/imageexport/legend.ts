import type { TFunction } from 'i18next'
import type { EntityType } from '@/lib/catalog.generated'
import { CATEGORY_COLORS, typeName, UNKNOWN_COLOR } from '../graph/catalog'
import { RAMPS } from '../viewlets/scale'
import type { Legend } from '../viewlets/scale'
import type { ImageTheme, LegendItem } from './scene'

type T = TFunction

/** Los tipos que aparecen, de más a menos entidades, con el color de su categoría. */
export function typeLegend(typeIds: Iterable<string>, types: EntityType[], lang: string, t: T, iconOf: Record<string, string> = {}): LegendItem[] {
  const count = new Map<string, number>()
  for (const id of typeIds) count.set(id, (count.get(id) ?? 0) + 1)
  const byId = new Map(types.map((ty) => [ty.id as string, ty]))
  return [...count.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([id, n]) => {
      const ty = byId.get(id)
      const name = ty ? typeName(ty, lang) : id
      const item: LegendItem = { color: ty ? CATEGORY_COLORS[ty.category] : UNKNOWN_COLOR, label: t('imageexport.legend_type', { name, count: n }) }
      if (iconOf[id]) item.icon = iconOf[id]
      return item
    })
}

/** La leyenda del «Ver por» activo, si la hay y tiene algo que contar. */
export function viewletLegend(legend: Legend | null, theme: ImageTheme, lang: string, t: T): LegendItem[] | null {
  if (!legend || legend.kind === 'empty') return null
  if (legend.kind === 'range') {
    const ramp = RAMPS[theme]
    const fmt = (v: number) => new Intl.NumberFormat(lang, { maximumSignificantDigits: 3 }).format(v)
    return [
      { color: ramp[0], label: fmt(legend.min) },
      { color: ramp[ramp.length - 1]!, label: fmt(legend.max) },
    ]
  }
  return legend.groups.map((g, i) => ({ color: g.color, label: t('viewlet.group_item', { n: i + 1, count: g.count }) }))
}
