import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Trash2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { Dialog } from '@/ui/Dialog'
import { TextInput } from '@/ui/Field'
import { Panel } from '@/ui/Page'
import { errorText } from '@/lib/errors'
import type { Graph } from '@/lib/types'
import { NewGraphImport } from '../importexport/NewGraphImport'
import { createGraph, deleteGraph, listGraphs, renameGraph } from './api'

export function GraphsSection({ caseId, canEdit }: { caseId: string; canEdit: boolean }) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const key = ['graphs', caseId]
  const graphs = useQuery({ queryKey: key, queryFn: () => listGraphs(caseId) })
  const [newName, setNewName] = useState('')
  const [renaming, setRenaming] = useState<Graph | null>(null)
  const [renameValue, setRenameValue] = useState('')
  const [deleting, setDeleting] = useState<Graph | null>(null)
  const refresh = () => qc.invalidateQueries({ queryKey: key })

  const create = useMutation({
    mutationFn: () => createGraph(caseId, newName.trim()),
    onSuccess: () => {
      setNewName('')
      void refresh()
    },
  })
  const rename = useMutation({
    mutationFn: () => renameGraph(renaming!.id, renameValue.trim()),
    onSuccess: () => {
      setRenaming(null)
      void refresh()
    },
  })
  const remove = useMutation({
    mutationFn: () => deleteGraph(deleting!.id),
    onSuccess: () => {
      setDeleting(null)
      void refresh()
    },
  })

  const onCreate = (e: FormEvent) => {
    e.preventDefault()
    if (newName.trim()) create.mutate()
  }
  const onRename = (e: FormEvent) => {
    e.preventDefault()
    if (renameValue.trim()) rename.mutate()
  }

  return (
    <Panel title={t('graphs.title')}>
      {graphs.isError && <Alert>{errorText(t, graphs.error)}</Alert>}
      {graphs.data?.length === 0 && <p className="text-ink-2">{t('graphs.empty')}</p>}
      <ul className="divide-y divide-line">
        {graphs.data?.map((g) => (
          <li key={g.id} className="flex flex-wrap items-center justify-between gap-s2 py-s2">
            <Link
              to={`/cases/${caseId}/graphs/${g.id}`}
              aria-label={t('graph.open_named', { name: g.name })}
              className="min-w-0 break-words font-medium text-accent underline-offset-2 hover:underline"
            >
              {g.name}
            </Link>
            {canEdit && (
              <span className="flex gap-s1">
                <Button
                  variant="ghost"
                  aria-label={t('graphs.rename_named', { name: g.name })}
                  onClick={() => {
                    setRenaming(g)
                    setRenameValue(g.name)
                  }}
                >
                  <Pencil size={16} strokeWidth={1.75} aria-hidden />
                </Button>
                <Button variant="ghost" aria-label={t('graphs.delete_named', { name: g.name })} onClick={() => setDeleting(g)}>
                  <Trash2 size={16} strokeWidth={1.75} aria-hidden />
                </Button>
              </span>
            )}
          </li>
        ))}
      </ul>
      {canEdit && (
        <form onSubmit={onCreate} className="mt-s3 flex flex-wrap items-end gap-s2">
          <div className="min-w-0 flex-1 basis-48">
            <TextInput label={t('graphs.new_name')} value={newName} onChange={(e) => setNewName(e.target.value)} />
          </div>
          <Button type="submit" variant="primary" loading={create.isPending}>
            {t('graphs.create')}
          </Button>
          <NewGraphImport caseId={caseId} />
        </form>
      )}
      {create.error ? <Alert className="mt-s2">{errorText(t, create.error)}</Alert> : null}

      <Dialog open={renaming !== null} title={t('graphs.rename_title')} onClose={() => setRenaming(null)}>
        <form onSubmit={onRename} className="flex flex-col gap-s4">
          <TextInput label={t('graphs.new_name')} value={renameValue} onChange={(e) => setRenameValue(e.target.value)} />
          {rename.error ? <Alert>{errorText(t, rename.error)}</Alert> : null}
          <div className="flex gap-s2">
            <Button type="submit" variant="primary" size="lg" loading={rename.isPending}>
              {t('common.save')}
            </Button>
            <Button size="lg" onClick={() => setRenaming(null)}>
              {t('common.cancel')}
            </Button>
          </div>
        </form>
      </Dialog>

      <Dialog open={deleting !== null} title={t('graphs.delete_title')} onClose={() => setDeleting(null)}>
        <p className="mb-s4 text-16">{t('graphs.delete_body', { name: deleting?.name ?? '' })}</p>
        {remove.error ? <Alert className="mb-s4">{errorText(t, remove.error)}</Alert> : null}
        <div className="flex gap-s2">
          <Button variant="danger" size="lg" loading={remove.isPending} onClick={() => remove.mutate()}>
            {t('graphs.delete_confirm')}
          </Button>
          <Button size="lg" onClick={() => setDeleting(null)}>
            {t('common.cancel')}
          </Button>
        </div>
      </Dialog>
    </Panel>
  )
}
