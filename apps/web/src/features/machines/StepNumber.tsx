import { stepVar } from './stepColors'

/**
 * Número de un paso en un círculo con su color de paso (DESIGN_SYSTEM §17.1). El número va en texto: el color
 * nunca es la única pista. El borde lleva el color y el número va en `--ink` para que se lea en los dos temas.
 */
export function StepNumber({ index }: { index: number }) {
  return (
    <span
      className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full border-2 bg-panel text-12 font-semibold tabular-nums text-ink"
      style={{ borderColor: stepVar(index) }}
    >
      {index + 1}
    </span>
  )
}
