import type { ReactNode } from 'react'

/** Chip de estado: punto de color + texto. */
export function Badge({ color = 'var(--ink-2)', children }: { color?: string; children: ReactNode }) {
  return (
    <span className="inline-flex shrink-0 items-center gap-s1 whitespace-nowrap rounded-sm border border-line px-s2 py-px text-12">
      <span aria-hidden className="h-2 w-2 rounded-full" style={{ background: color }} />
      {children}
    </span>
  )
}
