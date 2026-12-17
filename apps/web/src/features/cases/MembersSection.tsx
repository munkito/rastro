import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { SelectInput, TextInput } from '@/ui/Field'
import { Panel } from '@/ui/Page'
import { ApiError } from '@/lib/api'
import { errorText } from '@/lib/errors'
import { CASE_ROLES } from '@/lib/types'
import type { CaseRole } from '@/lib/types'
import { listMembers, lookupUser, removeMember, setMember } from './api'

interface Props {
  caseId: string
  canManage: boolean
}

export function MembersSection({ caseId, canManage }: Props) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const key = ['members', caseId]
  const members = useQuery({ queryKey: key, queryFn: () => listMembers(caseId) })
  const [username, setUsername] = useState('')
  const [role, setRole] = useState<CaseRole>('viewer')
  const refresh = () => qc.invalidateQueries({ queryKey: key })

  const change = useMutation({
    mutationFn: (v: { userId: string; role: CaseRole }) => setMember(caseId, v.userId, v.role),
    onSuccess: () => void refresh(),
  })
  const add = useMutation({
    // El owner escribe el nombre; se resuelve a id y después se añade el miembro.
    mutationFn: async () => {
      try {
        const found = await lookupUser(username.trim())
        await setMember(caseId, found.id, role)
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) throw new ApiError(404, 'user_not_found')
        throw e
      }
    },
    onSuccess: () => {
      setUsername('')
      void refresh()
    },
  })
  const remove = useMutation({
    mutationFn: (uid: string) => removeMember(caseId, uid),
    onSuccess: () => void refresh(),
  })

  const onAdd = (e: FormEvent) => {
    e.preventDefault()
    if (username.trim()) add.mutate()
  }
  const err = change.error ?? remove.error ?? add.error

  return (
    <Panel title={t('members.title')}>
      {members.isError && <Alert>{errorText(t, members.error)}</Alert>}
      <ul className="divide-y divide-line">
        {members.data?.map((m) => (
          <li key={m.user_id} className="flex flex-wrap items-center justify-between gap-s2 py-s2">
            <span className="min-w-0 break-words font-medium">{m.username}</span>
            {canManage ? (
              <span className="flex items-center gap-s1">
                <select
                  aria-label={t('members.role_of', { name: m.username })}
                  value={m.role}
                  onChange={(e) => change.mutate({ userId: m.user_id, role: e.target.value as CaseRole })}
                  className="min-h-[44px] rounded-sm border border-line-strong bg-panel px-s2 text-14 pointer-fine:h-8 pointer-fine:min-h-0"
                >
                  {CASE_ROLES.map((r) => (
                    <option key={r} value={r}>
                      {t(`case_role.${r}`)}
                    </option>
                  ))}
                </select>
                <Button variant="ghost" aria-label={t('members.remove_named', { name: m.username })} onClick={() => remove.mutate(m.user_id)}>
                  <Trash2 size={16} strokeWidth={1.75} aria-hidden />
                </Button>
              </span>
            ) : (
              <span className="text-ink-2">{t(`case_role.${m.role}`)}</span>
            )}
          </li>
        ))}
      </ul>
      {err ? <Alert className="mt-s2">{errorText(t, err)}</Alert> : null}
      {canManage && (
        <form onSubmit={onAdd} className="mt-s3 flex flex-wrap items-end gap-s2">
          <div className="min-w-0 flex-1 basis-48">
            <TextInput
              label={t('members.username')}
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              className="font-mono"
            />
          </div>
          <div className="basis-36">
            <SelectInput label={t('members.role')} value={role} onChange={(e) => setRole(e.target.value as CaseRole)}>
              {CASE_ROLES.map((r) => (
                <option key={r} value={r}>
                  {t(`case_role.${r}`)}
                </option>
              ))}
            </SelectInput>
          </div>
          <Button type="submit" variant="primary" loading={add.isPending}>
            {t('members.add')}
          </Button>
        </form>
      )}
    </Panel>
  )
}
