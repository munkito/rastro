/** Pasos de una machine en llano, para el diálogo de lanzar y el panel de ejecución. */
import type { TFunction } from 'i18next'
import type { MachineDef, MachineStep } from '@/lib/catalog.generated'

export function stepKind(step: MachineStep): string {
  return Object.keys(step).find((k) => ['run', 'parallel', 'filter', 'select', 'bookmark', 'delete_unselected', 'prompt_user', 'wait'].includes(k)) ?? 'unknown'
}

/** Transforms que lanza un paso (`run` o las ramas de `parallel`). */
export function stepTransforms(step: MachineStep | undefined): string[] {
  if (!step) return []
  if ('run' in step && typeof step.run === 'string') return [step.run]
  if ('parallel' in step && Array.isArray(step.parallel)) return step.parallel.map((b) => b.run).filter((r): r is string => typeof r === 'string')
  return []
}

/** Pasos de primer nivel de una definición (una definición rota da una lista vacía). */
export const defSteps = (def: MachineDef | null | undefined): MachineStep[] => (Array.isArray(def?.steps) ? def.steps : [])

/** «Seleccionar nombres DNS» si el filtro dice el tipo; si no, el genérico «Seleccionar…». */
function withType(t: TFunction, kind: 'filter' | 'select', type: string | undefined, typeOf?: (id: string) => string): string {
  return type && typeOf ? t(`machines.kind.${kind}_type`, { type: typeOf(type) }) : t(`machines.kind.${kind}`)
}

export interface StepText {
  name: string
  /** Detalle técnico (expresión, tipo) que va en mono debajo, si lo hay. */
  detail: string | null
}

const filterDetail = (f: { type?: string; where?: string; bookmark?: string } | undefined) =>
  [f?.type, f?.where, f?.bookmark].filter(Boolean).join(' · ') || null

/** Nombre en llano de un paso: el del transform, «Filtrar…», «Seleccionar nombre DNS», «Preguntar…»… `typeOf` da el nombre de un tipo. */
export function stepText(t: TFunction, step: MachineStep | undefined, kind: string, nameOf: (id: string) => string, typeOf?: (id: string) => string): StepText {
  if (!step) return { name: t(`machines.kind.${kind}`, { defaultValue: t('machines.kind.unknown') }), detail: null }
  if ('run' in step) return { name: step.name || nameOf(step.run), detail: null }
  if ('parallel' in step) return { name: t('machines.kind.parallel_of', { names: step.parallel.map((b) => b.name || nameOf(b.run)).join(', ') }), detail: null }
  if ('filter' in step) return { name: withType(t, 'filter', step.filter?.type, typeOf), detail: filterDetail(step.filter) }
  if ('select' in step) return { name: withType(t, 'select', step.select?.type, typeOf), detail: filterDetail(step.select) }
  if ('bookmark' in step) return { name: t('machines.kind.bookmark', { color: t(`graph.bookmark.${step.bookmark}`, { defaultValue: step.bookmark }) }), detail: null }
  if ('delete_unselected' in step) return { name: t('machines.kind.delete_unselected'), detail: null }
  if ('prompt_user' in step) {
    const text = typeof step.prompt_user === 'string' ? step.prompt_user : step.prompt_user?.text
    return { name: t('machines.kind.prompt_user'), detail: text ?? null }
  }
  if ('wait' in step) return { name: t('machines.kind.wait', { count: step.wait }), detail: null }
  return { name: t('machines.kind.unknown'), detail: null }
}
