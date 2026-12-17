import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'

/** Input superpuesto al nodo (F1-06): Intro guarda, Escape cancela, perder el foco guarda. */
export function NodeEditor({
  initial,
  x,
  y,
  mono,
  onDone,
}: {
  initial: string
  x: number
  y: number
  mono: boolean
  onDone: (value: string | null) => void
}) {
  const { t } = useTranslation()
  const ref = useRef<HTMLInputElement>(null)
  const done = useRef(false)
  useEffect(() => {
    ref.current?.focus()
    ref.current?.select()
  }, [])
  const finish = (v: string | null) => {
    if (done.current) return
    done.current = true
    onDone(v)
  }
  return (
    <input
      ref={ref}
      defaultValue={initial}
      aria-label={t('graph.edit.label')}
      maxLength={2048}
      onKeyDown={(e) => {
        e.stopPropagation()
        if (e.key === 'Enter') finish(e.currentTarget.value)
        else if (e.key === 'Escape') finish(null)
      }}
      onBlur={(e) => finish(e.currentTarget.value)}
      style={{ left: x, top: y }}
      className={`absolute z-10 w-56 -translate-x-1/2 -translate-y-1/2 rounded-sm border-2 border-accent bg-panel px-s2 py-s1 text-14 text-ink shadow-float ${mono ? 'font-mono' : ''}`}
    />
  )
}
