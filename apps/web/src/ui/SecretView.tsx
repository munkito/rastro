import { useEffect, useId, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Copy } from 'lucide-react'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'

/**
 * Salida protegida de la ventana del secreto: Escape no lo destruye, pide confirmación en línea («¿Ya lo has
 * copiado?»). Una segunda pulsación de Escape vuelve al secreto.
 */
export function useSecretExit(finish: () => void) {
  const [asking, setAsking] = useState(false)
  return { asking, finish, request: () => setAsking((a) => !a), keep: () => setAsking(false) }
}
export type SecretExit = ReturnType<typeof useSecretExit>

/** Textos de la ventana del secreto (ya traducidos): cada función la rellena con los suyos. */
export interface SecretLabels {
  once: string
  field: string
  copy: string
  copied: string
  copyFailed: string
  done: string
  exitQuestion: string
  exitText: string
  exitKeep: string
  exitClose: string
}

/**
 * Un secreto mostrado una sola vez en un campo de solo lectura (DESIGN_SYSTEM §17.2 y §18): el secreto de un
 * webhook o un token personal. Solo vive en las propiedades de este componente: nunca pasa por la caché de
 * TanStack Query. `children` es la ayuda opcional (un `<details>`) que va bajo el campo.
 */
export function SecretView({ secret, exit, labels, children }: { secret: string; exit: SecretExit; labels: SecretLabels; children?: ReactNode }) {
  const [copied, setCopied] = useState<'ok' | 'fail' | null>(null)
  const inputId = useId()
  const input = useRef<HTMLInputElement>(null)
  const keepBtn = useRef<HTMLButtonElement>(null)
  const asked = useRef(false)
  // el botón que tenía el foco desaparece al llegar el secreto: el foco pasa al campo del secreto
  useEffect(() => input.current?.focus(), [])
  useEffect(() => {
    if (exit.asking) keepBtn.current?.focus()
    else if (asked.current) input.current?.focus()
    asked.current = exit.asking
  }, [exit.asking])
  const copy = async () => {
    input.current?.select()
    try {
      await navigator.clipboard.writeText(secret)
      setCopied('ok')
    } catch {
      setCopied('fail')
    }
  }
  return (
    <div className="flex flex-col gap-s3 text-14">
      <Alert kind="info">{labels.once}</Alert>
      <div>
        <label htmlFor={inputId} className="text-13 font-medium">
          {labels.field}
        </label>
        <div className="mt-s1 flex gap-s2">
          <input
            id={inputId}
            ref={input}
            readOnly
            value={secret}
            onFocus={(e) => e.currentTarget.select()}
            className="min-h-[44px] min-w-0 flex-1 rounded-sm border border-line-strong bg-panel px-s2 font-mono text-13 pointer-fine:h-8 pointer-fine:min-h-0"
          />
          <Button onClick={() => void copy()}>
            <Copy size={16} strokeWidth={1.75} aria-hidden />
            {labels.copy}
          </Button>
        </div>
        <p role="status" className="mt-s1 min-h-5 text-13 text-ink-2">
          {copied === 'ok' ? labels.copied : copied === 'fail' ? labels.copyFailed : ''}
        </p>
      </div>
      {children}
      {exit.asking && (
        <div role="group" aria-labelledby={`${inputId}-exit`} className="rounded-md border border-warn p-s3">
          <p id={`${inputId}-exit`} className="font-medium">
            {labels.exitQuestion}
          </p>
          <p className="mt-s1 text-13 text-ink-2">{labels.exitText}</p>
          <div className="mt-s2 flex flex-wrap justify-end gap-s2">
            <Button ref={keepBtn} variant="primary" onClick={exit.keep}>
              {labels.exitKeep}
            </Button>
            <Button onClick={exit.finish}>{labels.exitClose}</Button>
          </div>
        </div>
      )}
      <div className="flex justify-end">
        <Button variant="primary" onClick={exit.finish}>
          {labels.done}
        </Button>
      </div>
    </div>
  )
}
