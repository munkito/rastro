import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { SelectInput, TextInput } from '@/ui/Field'
import { Panel } from '@/ui/Page'
import { errorText } from '@/lib/errors'
import { CASE_ROLES } from '@/lib/types'
import type { CaseRole, GlobalRole } from '@/lib/types'
import { listUsers } from '@/features/admin/api'
import { listMembers, removeMember, setMember } from './api'

interface Props {
  caseId: string
  canManage: boolean
  globalRole: GlobalRole | undefined
}

export function MembersSection({ caseId, canManage, globalRole }: Props) {
  const { t } = useTranslation()
  const qc = useQueryClient()
  const key = ['members', caseId]
  const members = useQuery({ queryKey: key, queryFn: () => listMembers(caseId) })
  // Solo el admin puede listar usuarios; el resto introduce el id.
  const isAdmin = globalRole === 'admin'
  const users = useQuery({ queryKey: ['users'], queryFn: listUsers, enabled: isAdmin && canManage })
  const [userId, setUserId] = useState('')
  const [role, setRole] = useState<CaseRole>('viewer')
  const refresh = () => qc.invalidateQueries({ queryKey: key })

  const change = useMutation({
    mutationFn: (v: { userId: string; role: CaseRole }) => setMember(caseId, v.userId, v.role),
    onSuccess: () => void refresh(),
  })
  const add = useMutation({
    mutationFn: () => setMember(caseId, userId.trim(), role),
    onSuccess: () => {
      setUserId('')
      void refresh()
    },
  })
  const remove = useMutation({
    mutationFn: (uid: string) => removeMember(caseId, uid),
    onSuccess: () => void refresh(),
  })

  const onAdd = (e: FormEvent) => {
    e.preventDefault()
    if (userId.trim()) add.mutate()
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
                  className="min-h-[44px] rounded-sm border border-line bg-panel px-s2 text-14 pointer-fine:h-8 pointer-fine:min-h-0"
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
            {isAdmin ? (
              <SelectInput label={t('members.user')} value={userId} onChange={(e) => setUserId(e.target.value)}>
                <option value="">{t('cases.fields.choose')}</option>
                {users.data?.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.username}
                  </option>
                ))}
              </SelectInput>
            ) : (
              <TextInput label={t('members.user_id')} value={userId} onChange={(e) => setUserId(e.target.value)} />
            )}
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
