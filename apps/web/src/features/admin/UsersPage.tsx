import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Alert } from '@/ui/Alert'
import { Button } from '@/ui/Button'
import { SelectInput, TextInput } from '@/ui/Field'
import { Badge } from '@/ui/Badge'
import { Page, Panel, TableWrap, td, th } from '@/ui/Page'
import { errorText } from '@/lib/errors'
import { useFocusFirstInvalid } from '@/lib/useFocusInvalid'
import { GLOBAL_ROLES } from '@/lib/types'
import type { GlobalRole } from '@/lib/types'
import { createUser, listUsers } from './api'

const USERNAME = /^[a-z0-9._-]{3,32}$/

export function UsersPage() {
  const { t, i18n } = useTranslation()
  const qc = useQueryClient()
  const users = useQuery({ queryKey: ['users'], queryFn: listUsers })
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState<GlobalRole>('analyst')
  const [errs, setErrs] = useState<{ username?: string; password?: string }>({})

  const { ref, request } = useFocusFirstInvalid()
  const create = useMutation({
    mutationFn: () => createUser({ username, password, role, locale: i18n.language }),
    onSuccess: () => {
      setUsername('')
      setPassword('')
      void qc.invalidateQueries({ queryKey: ['users'] })
    },
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const found: typeof errs = {}
    if (!USERNAME.test(username)) found.username = t('users.validation.username')
    if (password.length < 12) found.password = t('users.validation.password')
    setErrs(found)
    if (!found.username && !found.password) create.mutate()
    else request()
  }

  return (
    <Page title={t('users.title')}>
      <Panel title={t('users.new')}>
        <form ref={ref} onSubmit={submit} noValidate className="grid gap-s4 sm:grid-cols-2">
          <TextInput label={t('users.username')} required value={username} error={errs.username} onChange={(e) => setUsername(e.target.value)} autoComplete="off" />
          <TextInput label={t('users.password')} required type="password" value={password} error={errs.password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
          <SelectInput label={t('users.role')} value={role} onChange={(e) => setRole(e.target.value as GlobalRole)}>
            {GLOBAL_ROLES.map((r) => (
              <option key={r} value={r}>
                {t(`global_role.${r}`)}
              </option>
            ))}
          </SelectInput>
          <div className="flex items-end">
            <Button type="submit" variant="primary" loading={create.isPending}>
              {t('users.create')}
            </Button>
          </div>
          {create.error ? <Alert className="sm:col-span-2">{errorText(t, create.error)}</Alert> : null}
        </form>
      </Panel>
      {users.isError && <Alert>{errorText(t, users.error)}</Alert>}
      {users.data && (
        <TableWrap label={t('users.title')}>
          <thead>
            <tr>
              <th className={th}>{t('users.username')}</th>
              <th className={th}>{t('users.role')}</th>
              <th className={th}>{t('users.mfa')}</th>
              <th className={th}>{t('users.created')}</th>
            </tr>
          </thead>
          <tbody>
            {users.data.map((u) => (
              <tr key={u.id}>
                <td className={`${td} font-mono`}>{u.username}</td>
                <td className={td}>{t(`global_role.${u.role}`)}</td>
                <td className={td}>
                  <Badge color={u.mfa_enabled ? 'var(--ok)' : 'var(--warn)'}>{u.mfa_enabled ? t('users.mfa_on') : t('users.mfa_off')}</Badge>
                </td>
                <td className={`${td} font-mono`}>{u.created_at.slice(0, 10)}</td>
              </tr>
            ))}
          </tbody>
        </TableWrap>
      )}
    </Page>
  )
}
