import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'
import type { EntityFact } from './facts'

/** Datos por tipo de los paquetes activados (F6c, ADR 0018). Es del propio Rastro: no consulta ninguna fuente. */
export const useEntityDetails = () =>
  useQuery({
    queryKey: ['catalog', 'entity-details'],
    queryFn: () => api<Record<string, EntityFact[]>>('/catalog/entity-details'),
    staleTime: 10 * 60_000,
  })
