import type { ReactNode, Ref } from 'react'
import { cn } from './cn'
import { useDocumentTitle } from '@/lib/useDocumentTitle'

export function Page({ title, actions, children }: { title: string; actions?: ReactNode; children: ReactNode }) {
  useDocumentTitle(title)
  return (
    <section className="mx-auto w-full max-w-5xl px-s4 py-s6">
      <div className="mb-s4 flex flex-wrap items-center justify-between gap-s3">
        <h1 className="min-w-0 break-words text-24 font-semibold">{title}</h1>
        {actions}
      </div>
      {children}
    </section>
  )
}

export function Panel({ title, actions, titleRef, children }: { title?: string; actions?: ReactNode; titleRef?: Ref<HTMLHeadingElement>; children: ReactNode }) {
  return (
    <div className="mb-s4 rounded-md border border-line bg-panel">
      {title && (
        <div className="flex min-h-9 flex-wrap items-center justify-between gap-s2 border-b border-line bg-panel-2 px-s3 py-s1">
          <h2 ref={titleRef} tabIndex={titleRef ? -1 : undefined} className="text-14 font-semibold outline-none">
            {title}
          </h2>
          {actions}
        </div>
      )}
      <div className="p-s3">{children}</div>
    </div>
  )
}

/**
 * Tabla con desplazamiento horizontal contenido dentro de su caja (nunca de la página).
 * Con `cards`, por debajo de 640 px cada fila es una tarjeta (cada `td` lleva `data-label`).
 */
export function TableWrap({ label, cards = false, children }: { label: string; cards?: boolean; children: ReactNode }) {
  return (
    <div className="overflow-x-auto" role="region" aria-label={label} tabIndex={0}>
      <table className={cn('w-full border-collapse text-left text-14', cards ? 'cards min-w-0 sm:min-w-[32rem]' : 'min-w-[32rem]')}>
        {children}
      </table>
    </div>
  )
}

export const th = 'border-b border-line bg-panel-2 px-s2 py-s1 text-13 font-semibold text-ink-2'
export const td = 'border-b border-line px-s2 py-s2 align-top'
