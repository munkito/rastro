import './texts'
import { useEffect, useImperativeHandle, useRef, useState } from 'react'
import type { Ref } from 'react'
import { useTranslation } from 'react-i18next'
import type { MachineProblem } from '@/lib/catalog.generated'
import { editorLoader } from './editorLoader'
import type { YamlEditorHandle } from './yamlEditor'

export interface CodeEditorApi {
  goTo(line: number, col: number): void
  focus(): void
}

interface Props {
  value: string
  readOnly: boolean
  label: string
  describedBy?: string
  problems: MachineProblem[]
  onChange(value: string): void
  ref?: Ref<CodeEditorApi>
}

/** Alto del editor (y de su esqueleto mientras carga). */
const HEIGHT = 'h-[24rem] sm:h-[32rem]'

/** Editor YAML: carga CodeMirror bajo demanda; si el trozo no llega, un `textarea` en mono hace lo mismo. */
export function CodeEditor({ value, readOnly, label, describedBy, problems, onChange, ref }: Props) {
  const { t } = useTranslation()
  const host = useRef<HTMLDivElement>(null)
  const area = useRef<HTMLTextAreaElement>(null)
  const editor = useRef<YamlEditorHandle | null>(null)
  const [phase, setPhase] = useState<'loading' | 'ready' | 'fallback'>('loading')
  const change = useRef(onChange)
  change.current = onChange
  const initial = useRef(value)
  const marker = useRef((p: MachineProblem) => t('machines.editor.marker', { line: p.line, message: p.message }))
  marker.current = (p) => t('machines.editor.marker', { line: p.line, message: p.message })

  useEffect(() => {
    let alive = true
    editorLoader.load().then(
      (m) => {
        if (!alive || !host.current) return
        editor.current = m.createYamlEditor({
          parent: host.current,
          doc: initial.current,
          readOnly,
          label,
          describedBy,
          onChange: (v) => change.current(v),
          markerLabel: (p) => marker.current(p),
        })
        setPhase('ready')
      },
      () => alive && setPhase('fallback'),
    )
    return () => {
      alive = false
      editor.current?.destroy()
      editor.current = null
    }
    // el editor se crea una vez; el texto inicial y los cambios van por refs
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [readOnly])

  useEffect(() => {
    if (phase === 'ready') editor.current?.setProblems(problems)
  }, [problems, phase])

  useImperativeHandle(ref, () => ({
    goTo(line, col) {
      if (editor.current) return editor.current.goTo(line, col)
      const ta = area.current
      if (!ta) return
      const lines = ta.value.split('\n')
      const at = lines.slice(0, Math.max(0, line - 1)).reduce((n, l) => n + l.length + 1, 0) + Math.max(0, col - 1)
      ta.focus()
      ta.setSelectionRange(at, at)
    },
    focus: () => (editor.current ? editor.current.focus() : area.current?.focus()),
  }))

  return (
    <div className="relative min-w-0">
      {phase === 'loading' && (
        <div role="status" className={`${HEIGHT} w-full animate-pulse rounded-md border border-line bg-panel-2 motion-reduce:animate-none`}>
          <span className="sr-only">{t('machines.editor.loading')}</span>
        </div>
      )}
      {phase === 'fallback' ? (
        <textarea
          ref={area}
          value={value}
          readOnly={readOnly}
          aria-label={label}
          aria-describedby={describedBy}
          spellCheck={false}
          onChange={(e) => onChange(e.target.value)}
          className={`${HEIGHT} w-full rounded-md border border-line-strong bg-canvas p-s2 font-mono text-13`}
        />
      ) : (
        <div ref={host} data-machine-editor className={phase === 'ready' ? `${HEIGHT} overflow-hidden rounded-md border border-line-strong` : 'hidden'} />
      )}
    </div>
  )
}
