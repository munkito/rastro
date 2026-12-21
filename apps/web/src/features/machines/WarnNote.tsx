import type { ReactNode } from 'react'
import { TriangleAlert } from 'lucide-react'

/** Aviso que no es un error (borde y texto `--warn`), siempre con icono y texto (DESIGN_SYSTEM §2.2). */
export function WarnNote({ children, role = 'status' }: { children: ReactNode; role?: 'status' | 'alert' }) {
  return (
    <div role={role} className="flex items-start gap-s2 rounded-md border border-warn bg-panel px-s3 py-s2 text-13 text-warn">
      <TriangleAlert size={16} strokeWidth={1.75} className="mt-0.5 shrink-0" aria-hidden />
      <div className="min-w-0 break-words">{children}</div>
    </div>
  )
}
