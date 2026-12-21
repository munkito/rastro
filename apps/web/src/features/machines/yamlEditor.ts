/**
 * Editor YAML de machines con CodeMirror 6 (F5-06, DESIGN_SYSTEM §17.2). Este módulo **solo se carga con
 * `import()`** desde `CodeEditor.tsx`: CodeMirror va en su propio trozo y no pesa en el bundle inicial
 * (`scripts/check_bundle.mjs`).
 *
 * Teclado: el `defaultKeymap` de CodeMirror sin `indentWithTab`, así Tab sale del editor (WCAG 2.1.2); la sangría va
 * con `Ctrl+]` y `Ctrl+[` (`indentMore` e `indentLess` del propio `defaultKeymap`).
 */
import { defaultKeymap, history, historyKeymap } from '@codemirror/commands'
import { yaml } from '@codemirror/lang-yaml'
import { HighlightStyle, syntaxHighlighting } from '@codemirror/language'
import { EditorState, RangeSetBuilder, StateEffect, StateField } from '@codemirror/state'
import type { Extension } from '@codemirror/state'
import { Decoration, EditorView, gutter, GutterMarker, keymap, lineNumbers } from '@codemirror/view'
import type { DecorationSet } from '@codemirror/view'
import { tags } from '@lezer/highlight'
import type { MachineProblem } from '@/lib/catalog.generated'

export interface YamlEditorOptions {
  parent: HTMLElement
  doc: string
  readOnly: boolean
  /** Nombre accesible del área de texto y el id de la ayuda que la describe. */
  label: string
  describedBy?: string
  onChange(doc: string): void
  /** Nombre del marcador del margen de un problema («Error en la línea 3: …»). */
  markerLabel(p: MachineProblem): string
}

export interface YamlEditorHandle {
  setProblems(problems: MachineProblem[]): void
  /** Lleva el cursor a la línea y columna (desde 1) y le da el foco al editor. */
  goTo(line: number, col: number): void
  focus(): void
  destroy(): void
}

const setProblemsEffect = StateEffect.define<MachineProblem[]>()

class ProblemMarker extends GutterMarker {
  constructor(readonly text: string) {
    super()
  }
  override eq(other: ProblemMarker) {
    return other.text === this.text
  }
  override toDOM() {
    const el = document.createElement('span')
    if (!this.text) {
      // separador que solo reserva el ancho de la columna
      el.className = 'cm-problem-spacer'
      el.setAttribute('aria-hidden', 'true')
      el.textContent = '●'
      return el
    }
    el.className = 'cm-problem-marker'
    el.setAttribute('role', 'img')
    el.setAttribute('aria-label', this.text)
    el.title = this.text
    el.textContent = '●'
    return el
  }
}

/** Línea válida (desde 1) dentro del documento. */
const clampLine = (state: EditorState, line: number) => Math.min(Math.max(1, Math.trunc(line) || 1), state.doc.lines)

function decorate(state: EditorState, problems: MachineProblem[]): DecorationSet {
  const byLine = new Map<number, MachineProblem>()
  for (const p of problems) {
    const n = clampLine(state, p.line)
    if (!byLine.has(n)) byLine.set(n, p)
  }
  const b = new RangeSetBuilder<Decoration>()
  for (const n of [...byLine.keys()].sort((a, c) => a - c)) {
    const line = state.doc.line(n)
    const p = byLine.get(n)!
    b.add(line.from, line.from, Decoration.line({ class: 'cm-problem-line' }))
    const from = Math.min(line.to, line.from + Math.max(0, (Math.trunc(p.col) || 1) - 1))
    // una línea vacía o un problema al final de la línea: se subraya la línea entera
    const start = from < line.to ? from : line.from
    if (start < line.to) b.add(start, line.to, Decoration.mark({ class: 'cm-problem', attributes: { title: p.message } }))
  }
  return b.finish()
}

function problemsField(markerLabel: (p: MachineProblem) => string): Extension {
  const field = StateField.define<{ problems: MachineProblem[]; deco: DecorationSet }>({
    create: (state) => ({ problems: [], deco: decorate(state, []) }),
    update(value, tr) {
      let problems = value.problems
      for (const e of tr.effects) if (e.is(setProblemsEffect)) problems = e.value
      if (problems === value.problems && !tr.docChanged) return value
      // al editar, los problemas siguen en su línea hasta que llega la validación nueva
      return { problems, deco: decorate(tr.state, problems) }
    },
    provide: (f) => EditorView.decorations.from(f, (v) => v.deco),
  })
  const marks = gutter({
    class: 'cm-problem-gutter',
    lineMarker(view, line) {
      const n = view.state.doc.lineAt(line.from).number
      const p = view.state.field(field).problems.find((x) => clampLine(view.state, x.line) === n)
      return p ? new ProblemMarker(markerLabel(p)) : null
    },
    lineMarkerChange: (u) => u.transactions.some((tr) => tr.effects.some((e) => e.is(setProblemsEffect))) || u.docChanged,
    initialSpacer: () => new ProblemMarker(''),
  })
  return [field, marks]
}

const highlight = HighlightStyle.define([
  { tag: [tags.propertyName, tags.definition(tags.propertyName)], color: 'var(--accent)' },
  { tag: [tags.string, tags.special(tags.string), tags.number, tags.bool, tags.null], color: 'var(--info)' },
  { tag: [tags.comment, tags.lineComment, tags.meta], color: 'var(--ink-2)' },
  { tag: [tags.punctuation, tags.separator, tags.operator], color: 'var(--ink-2)' },
])

const theme = EditorView.theme({
  '&': { color: 'var(--ink)', backgroundColor: 'var(--canvas)', fontSize: '13px', height: '100%' },
  '&.cm-focused': { outline: '2px solid var(--accent)', outlineOffset: '2px' },
  '.cm-scroller': { fontFamily: '"JetBrains Mono Variable", "JetBrains Mono", ui-monospace, monospace', lineHeight: '1.6' },
  '.cm-content': { caretColor: 'var(--ink)', padding: '8px 0' },
  '.cm-cursor': { borderLeftColor: 'var(--ink)' },
  '.cm-gutters': { backgroundColor: 'var(--panel-2)', color: 'var(--ink-2)', borderRight: '1px solid var(--line)' },
  '.cm-activeLine': { backgroundColor: 'transparent' },
  '&.cm-focused .cm-selectionBackground, .cm-selectionBackground, ::selection': { backgroundColor: 'color-mix(in srgb, var(--accent) 30%, transparent)' },
  '.cm-problem': { textDecoration: 'underline wavy var(--err)', textUnderlineOffset: '3px' },
  '.cm-problem-line': { backgroundColor: 'color-mix(in srgb, var(--err) 8%, transparent)' },
  '.cm-problem-gutter': { width: '16px' },
  '.cm-problem-marker': { color: 'var(--err)', display: 'inline-block', width: '16px', textAlign: 'center' },
})

export function createYamlEditor(o: YamlEditorOptions): YamlEditorHandle {
  const attrs: Record<string, string> = { 'aria-label': o.label, 'aria-multiline': 'true' }
  if (o.describedBy) attrs['aria-describedby'] = o.describedBy
  if (o.readOnly) attrs['aria-readonly'] = 'true'
  const view = new EditorView({
    parent: o.parent,
    state: EditorState.create({
      doc: o.doc,
      extensions: [
        lineNumbers(),
        problemsField(o.markerLabel),
        history(),
        // sin indentWithTab: Tab y Mayús+Tab mueven el foco fuera del editor
        keymap.of([...defaultKeymap, ...historyKeymap]),
        yaml(),
        syntaxHighlighting(highlight),
        theme,
        EditorState.tabSize.of(2),
        EditorState.readOnly.of(o.readOnly),
        EditorView.contentAttributes.of(attrs),
        EditorView.updateListener.of((u) => {
          if (u.docChanged) o.onChange(u.state.doc.toString())
        }),
      ],
    }),
  })
  return {
    setProblems: (problems) => view.dispatch({ effects: setProblemsEffect.of(problems) }),
    goTo(line, col) {
      const l = view.state.doc.line(clampLine(view.state, line))
      const pos = Math.min(l.to, l.from + Math.max(0, (Math.trunc(col) || 1) - 1))
      view.dispatch({ selection: { anchor: pos }, scrollIntoView: true })
      view.focus()
    },
    focus: () => view.focus(),
    destroy: () => view.destroy(),
  }
}
