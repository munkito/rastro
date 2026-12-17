import type { Overlay } from './interactions'

/** Rectángulo, lazo o línea de enlace que se dibuja mientras dura el gesto. */
export function OverlayView({ o }: { o: Overlay }) {
  if (!o) return null
  return (
    <svg className="pointer-events-none absolute inset-0 h-full w-full" aria-hidden>
      {o.kind === 'rect' && (
        <rect
          x={Math.min(o.x0, o.x1)}
          y={Math.min(o.y0, o.y1)}
          width={Math.abs(o.x1 - o.x0)}
          height={Math.abs(o.y1 - o.y0)}
          fill="var(--accent)"
          fillOpacity={0.12}
          stroke="var(--accent)"
          strokeWidth={1}
        />
      )}
      {o.kind === 'lasso' && (
        <polygon
          points={o.pts.map((p) => `${p.x},${p.y}`).join(' ')}
          fill="var(--accent)"
          fillOpacity={0.12}
          stroke="var(--accent)"
          strokeWidth={1}
          strokeDasharray="4 3"
        />
      )}
      {o.kind === 'link' && (
        <line x1={o.x0} y1={o.y0} x2={o.x1} y2={o.y1} stroke="var(--accent)" strokeWidth={2} strokeDasharray="6 4" />
      )}
    </svg>
  )
}
