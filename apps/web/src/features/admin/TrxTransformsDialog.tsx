import { useId, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { TextArea } from '@/ui/Field'
import { useAction } from '@/lib/useAction'
import { useFocusFirstInvalid } from '@/lib/useFocusInvalid'
import { SERVERS_KEY, setTrxTransforms } from './remoteApi'
import type { RemoteServer } from './remoteApi'
import { errorInfo, remoteErrorText } from './remoteErrors'

const TEMPLATE = [
  { id: 'mi_transform', trx_name: 'MiTransform', display_name: 'Mi transform', input: ['rastro.Domain'], outputs: ['rastro.Phrase'], active: false, personal_data: false },
]
const TEMPLATE_JSON = JSON.stringify(TEMPLATE, null, 2)

/** Agrupa los motivos del 422 por transform: «transform 'x': motivo». Lo que no nombra a ninguno va con id `null`. */
export function groupIssues(info: string[]): { id: string | null; reason: string }[] {
  return info.map((line) => {
    const m = /^transform '([^']*)':\s*(.*)$/s.exec(line)
    return m ? { id: m[1]!, reason: m[2]! } : { id: null, reason: line }
  })
}

/** Línea y columna (desde 1) de una posición de `text`. */
export function lineCol(text: string, pos: number): { line: number; col: number } {
  const before = text.slice(0, Math.max(0, Math.min(pos, text.length)))
  const lines = before.split('\n')
  return { line: lines.length, col: lines[lines.length - 1]!.length + 1 }
}

/** Traduce el error de `JSON.parse` a «error de sintaxis en la línea L, columna C»; sin posición, un mensaje genérico. */
export function syntaxMessage(t: TFunction, message: string, text: string): string {
  const lc = /line (\d+) column (\d+)/.exec(message)
  if (lc) return t('remote.trx.syntax_at', { line: lc[1], col: lc[2] })
  const pos = /position (\d+)/.exec(message)
  if (pos) {
    const { line, col } = lineCol(text, Number(pos[1]))
    return t('remote.trx.syntax_at', { line, col })
  }
  return t('remote.trx.syntax_generic')
}

/** Editor de la lista de transforms de un servidor TRX (JSON). Sustituye a la anterior. */
export function TrxTransformsDialog({ server, onClose }: { server: RemoteServer; onClose: () => void }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const issuesId = useId()
  const current = server.manifest?.transforms ?? []
  const initial = JSON.stringify(current.length > 0 ? current : TEMPLATE, null, 2)
  const [text, setText] = useState(initial)
  const [syntax, setSyntax] = useState<string | null>(null)
  const [confirming, setConfirming] = useState(false)
  const keepRef = useRef<HTMLButtonElement>(null)
  const save = useAction((list: unknown[]) => setTrxTransforms(server.id, list))
  const { detail, info } = errorInfo(save.error)
  const issues = detail === 'transforms_invalid' ? groupIssues(info) : []
  const { ref, request } = useFocusFirstInvalid(issues.length > 0 ? issues : null)
  const dirty = text !== initial

  const tryClose = () => {
    if (confirming) return setConfirming(false)
    if (dirty) {
      setConfirming(true)
      setTimeout(() => keepRef.current?.focus(), 0)
    } else onClose()
  }
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    save.reset()
    let parsed: unknown
    try {
      parsed = JSON.parse(text)
    } catch (x) {
      setSyntax(syntaxMessage(t, x instanceof Error ? x.message : '', text))
      return request()
    }
    if (!Array.isArray(parsed)) {
      setSyntax(t('remote.trx.not_list'))
      return request()
    }
    setSyntax(null)
    const r = await save.run(parsed)
    if (r.ok) {
      void qc.invalidateQueries({ queryKey: SERVERS_KEY })
      onClose()
    }
  }
  const invalid = Boolean(syntax) || issues.length > 0

  return (
    <Dialog open wide title={t('remote.trx.title', { name: server.name })} onClose={tryClose}>
      <form ref={ref} onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-s3">
        <p className="text-14 text-ink-2">{t('remote.trx.intro')}</p>
        <dl className="grid gap-x-s3 gap-y-s1 text-13 text-ink-2 sm:grid-cols-[max-content_1fr]">
          {(['id', 'trx_name', 'display_name', 'input', 'outputs', 'active', 'personal_data'] as const).map((f) => (
            <div key={f} className="contents">
              <dt className="font-mono text-ink">{f}</dt>
              <dd>{t(`remote.trx.field.${f}`)}</dd>
            </div>
          ))}
        </dl>
        <TextArea
          label={t('remote.trx.label')}
          hint={t('remote.trx.hint')}
          error={syntax ?? undefined}
          aria-invalid={invalid || undefined}
          describedByExtra={issues.length > 0 ? issuesId : undefined}
          rows={16}
          spellCheck={false}
          className="font-mono text-13"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <div>
          <Button variant="ghost" onClick={() => setText(TEMPLATE_JSON)}>
            {t('remote.trx.restore')}
          </Button>
        </div>
        {issues.length > 0 && (
          <Alert>
            <p className="font-medium">{t('remote.trx.rejected')}</p>
            <ul id={issuesId} className="mt-s1 list-disc pl-s4">
              {issues.map((i, n) => (
                <li key={n}>{i.id ? t('remote.trx.issue', { id: i.id, reason: i.reason }) : i.reason}</li>
              ))}
            </ul>
          </Alert>
        )}
        {save.error && issues.length === 0 ? <Alert>{remoteErrorText(t, save.error)}</Alert> : null}
        {confirming ? (
          <Alert kind="info">
            <p className="mb-s2">{t('remote.trx.discard_confirm')}</p>
            <div className="flex flex-wrap gap-s2">
              <Button ref={keepRef} variant="secondary" onClick={() => setConfirming(false)}>
                {t('remote.trx.keep_editing')}
              </Button>
              <Button variant="danger" onClick={onClose}>
                {t('remote.trx.discard')}
              </Button>
            </div>
          </Alert>
        ) : (
          <div className="flex justify-end gap-s2">
            <Button variant="ghost" onClick={tryClose}>
              {t('remote.cancel')}
            </Button>
            <Button type="submit" variant="primary" loading={save.pending}>
              {t('remote.trx.save')}
            </Button>
          </div>
        )}
      </form>
    </Dialog>
  )
}
