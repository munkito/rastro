import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { typeName, useCatalog } from '@/features/graph/catalog'

/** Inicial en minúscula para ir dentro de una frase, salvo siglas («URL interna» sigue igual). */
const lowerFirst = (s: string) => (s.length > 1 && s[1] === s[1]!.toUpperCase() && s[1] !== s[1]!.toLowerCase() ? s : s.charAt(0).toLocaleLowerCase() + s.slice(1))

/**
 * Nombre de un tipo dentro de una frase de paso («Seleccionar nombres DNS»): el plural de `machines.type_plural`
 * para los tipos del núcleo; para los demás, el nombre del catálogo con la inicial en minúscula (el catálogo no trae
 * plural). Sin nombre, el id.
 */
export function typeInSentence(t: TFunction, id: string, catalogName: string): string {
  const fallback = catalogName ? lowerFirst(catalogName) : id
  // solo ids «paquete.Nombre»: otro carácter (`:`) lo interpretaría i18next como separador
  if (!/^[\w-]+\.[\w-]+$/.test(id)) return fallback
  return t(`machines.type_plural.${id}`, { defaultValue: fallback })
}

/** Nombre de un tipo de entidad en el idioma activo, en plural y en minúscula, para los textos de los pasos. */
export function useTypeName(): (id: string) => string {
  const { t, i18n } = useTranslation()
  const cat = useCatalog()
  const types = new Map((cat.data?.types ?? []).map((ty) => [ty.id as string, ty]))
  return (id) => {
    const ty = types.get(id)
    return typeInSentence(t, id, ty ? typeName(ty, i18n.language) : '')
  }
}
