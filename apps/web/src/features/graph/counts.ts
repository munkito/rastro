import type { TFunction } from 'i18next'

/** «3 entidades, 2 enlaces» con plural y separador de miles según el idioma. */
export function countSummary(t: TFunction, entities: number, links: number): string {
  return `${t('graph.count.entities', { count: entities })}, ${t('graph.count.links', { count: links })}`
}

/** «2 descartadas, 1 repetida» (solo lo que no es 0); vacío si no hay nada. */
export function skippedSummary(t: TFunction, ignored: number, duplicates: number): string {
  return [
    ignored > 0 && t('graph.notice.pasted_ignored', { count: ignored }),
    duplicates > 0 && t('graph.notice.pasted_repeated', { count: duplicates }),
  ]
    .filter(Boolean)
    .join(', ')
}
