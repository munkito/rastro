import { useState } from 'react'
import type { FormEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { TextArea } from '@/ui/Field'
import { useAction } from '@/lib/useAction'
import { SERVERS_KEY, setTrxTransforms } from './remoteApi'
import type { RemoteServer } from './remoteApi'
import { errorInfo, remoteErrorText } from './remoteErrors'

const TEMPLATE = [
  { id: 'mi_transform', trx_name: 'MiTransform', display_name: 'Mi transform', input: ['rastro.Domain'], outputs: ['rastro.Phrase'], active: false, personal_data: false },
]

/** Agrupa los motivos del 422 por transform: «transform 'x': motivo». Lo que no nombra a ninguno va con id `null`. */
export function groupIssues(info: string[]): { id: string | null; reason: string }[] {
  return info.map((line) => {
    const m = /^transform '([^']*)':\s*(.*)$/s.exec(line)
    return m ? { id: m[1]!, reason: m[2]! } : { id: null, reason: line }
  })
}

/** Editor de la lista de transforms de un servidor TRX (JSON). Sustituye a la anterior. */
export function TrxTransformsDialog({ server, onClose }: { server: RemoteServer; onClose: () => void }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const current = server.manifest?.transforms ?? []
  const [text, setText] = useState(JSON.stringify(current.length > 0 ? current : TEMPLATE, null, 2))
  const [syntax, setSyntax] = useState<string | null>(null)
  const [notList, setNotList] = useState(false)
  const save = useAction((list: unknown[]) => setTrxTransforms(server.id, list))
  const { detail, info } = errorInfo(save.error)
  const issues = detail === 'transforms_invalid' ? groupIssues(info) : []

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    save.reset()
    let parsed: unknown
    try {
      parsed = JSON.parse(text)
    } catch (x) {
      setSyntax(x instanceof Error ? x.message : String(x))
      setNotList(false)
      return
    }
    if (!Array.isArray(parsed)) {
      setSyntax(t('remote.trx.not_list'))
      setNotList(true)
      return
    }
    setSyntax(null)
    setNotList(false)
    const r = await save.run(parsed)
    if (r.ok) {
      void qc.invalidateQueries({ queryKey: SERVERS_KEY })
      onClose()
    }
  }
  const invalid = Boolean(syntax) || issues.length > 0

  return (
    <Dialog open wide title={t('remote.trx.title', { name: server.name })} onClose={onClose}>
      <form onSubmit={(e) => void submit(e)} noValidate className="flex flex-col gap-s3">
        <p className="text-14 text-ink-2">{t('remote.trx.intro')}</p>
        <TextArea
          label={t('remote.trx.label')}
          hint={t('remote.trx.hint')}
          error={syntax ? (notList ? syntax : t('remote.trx.syntax', { message: syntax })) : undefined}
          aria-invalid={invalid || undefined}
          rows={16}
          spellCheck={false}
          className="font-mono text-13"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        {issues.length > 0 && (
          <Alert>
            <p className="font-medium">{t('remote.trx.rejected')}</p>
            <ul className="mt-s1 list-disc pl-s4">
              {issues.map((i, n) => (
                <li key={n}>{i.id ? t('remote.trx.issue', { id: i.id, reason: i.reason }) : i.reason}</li>
              ))}
            </ul>
          </Alert>
        )}
        {save.error && issues.length === 0 ? <Alert>{remoteErrorText(t, save.error)}</Alert> : null}
        <div className="flex justify-end gap-s2">
          <Button variant="ghost" onClick={onClose}>
            {t('remote.cancel')}
          </Button>
          <Button type="submit" variant="primary" loading={save.pending}>
            {t('remote.trx.save')}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}
