import { useTranslation } from 'react-i18next'
import { typeName, useCatalog } from '@/features/graph/catalog'

/** Nombre de un tipo de entidad en el idioma activo (el id si no se conoce), para los textos de los pasos. */
export function useTypeName(): (id: string) => string {
  const { i18n } = useTranslation()
  const cat = useCatalog()
  const types = new Map((cat.data?.types ?? []).map((ty) => [ty.id as string, ty]))
  return (id) => (types.get(id) ? typeName(types.get(id)!, i18n.language) : id)
}
