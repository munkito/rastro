import { screen, fireEvent } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { TopBar } from '@/app/TopBar'
import { mockFetch, renderApp, user } from '@/test/utils'
import type { Case, CaseRole, GlobalRole } from '@/lib/types'
import { CaseDetailPage } from './CaseDetailPage'
import { CasesListPage } from './CasesListPage'
import { canEditCase, canManageCase } from './permissions'

const theCase = (my_role: CaseRole | null): Case => ({
  id: 'c1', name: 'Caso uno', description: null, purpose: 'Investigar un posible fraude',
  legal_basis: 'consent', balancing_text: null, review_date: null, retention_until: '2999-01-01',
  status: 'open', tags: [], created_by: 'u1', created_at: '2026-01-01T00:00:00Z', my_role, agent_access: false,
})

function backend(role: GlobalRole, myRole: CaseRole | null = 'owner') {
  mockFetch((fullUrl) => {
    // Los listados piden ?limit=100 (paginación de la API): se compara solo la ruta.
    const url = fullUrl.split('?')[0] ?? fullUrl
    if (url === '/api/auth/me') return { body: user(role) }
    if (url === '/api/cases') return { body: [theCase(myRole)] }
    if (url === '/api/cases/c1') return { body: theCase(myRole) }
    if (url.endsWith('/graphs')) return { body: [{ id: 'g1', case_id: 'c1', name: 'Grafo 1', version: 1, created_at: '' }] }
    if (url.endsWith('/members')) return { body: [{ user_id: 'u1', username: 'ana', role: 'owner' }] }
    return { body: [] }
  })
}

describe('botón «Nuevo caso» según el rol global', () => {
  it.each([['admin', true], ['analyst', true], ['viewer', false], ['auditor', false]] as const)('%s -> %s', async (role, visible) => {
    backend(role)
    renderApp(<CasesListPage />)
    await screen.findByText('Caso uno')
    const link = screen.queryByRole('link', { name: 'Nuevo caso' })
    expect(Boolean(link)).toBe(visible)
  })

  it('la lista muestra base jurídica, retención y mi rol', async () => {
    backend('analyst')
    renderApp(<CasesListPage />)
    expect(await screen.findByText('Consentimiento')).toBeInTheDocument()
    expect(screen.getByText('2999-01-01')).toBeInTheDocument()
    expect(screen.getByText('Propietario')).toBeInTheDocument()
  })
})

describe('navegación de la barra superior según el rol', () => {
  it.each([
    ['admin', ['Usuarios', 'Auditoría']],
    ['auditor', ['Auditoría']],
    ['analyst', []],
    ['viewer', []],
  ] as const)('%s', async (role, extra) => {
    backend(role)
    renderApp(<TopBar />)
    await screen.findByRole('link', { name: 'Mi cuenta' })
    // las páginas de administración van tras el botón «Administración» (F6b-2), que solo ve un administrador
    if (role === 'admin') fireEvent.click(await screen.findByRole('button', { name: 'Administración' }))
    for (const name of extra) expect(await screen.findByRole('link', { name })).toBeInTheDocument()
    await new Promise((r) => setTimeout(r, 30))
    for (const name of ['Usuarios', 'Auditoría']) {
      expect(Boolean(screen.queryByRole('link', { name }))).toBe((extra as readonly string[]).includes(name))
    }
    expect(Boolean(screen.queryByRole('button', { name: 'Administración' }))).toBe(role === 'admin')
  })
})

describe('acciones del detalle según el rol', () => {
  const view = () => renderApp(<Routes><Route path="/cases/:id" element={<CaseDetailPage />} /></Routes>, '/cases/c1')

  it('owner analista: edita, borra y gestiona miembros', async () => {
    backend('analyst', 'owner')
    view()
    expect(await screen.findByRole('link', { name: 'Editar' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Borrar caso' })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Crear grafo' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Añadir miembro' })).toBeInTheDocument()
  })

  it('editor: edita pero no borra ni gestiona miembros', async () => {
    backend('analyst', 'editor')
    view()
    expect(await screen.findByRole('link', { name: 'Editar' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Borrar caso' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Añadir miembro' })).not.toBeInTheDocument()
  })

  it('viewer global, aunque sea owner: solo lectura salvo gestionar el caso', async () => {
    backend('viewer', 'owner')
    view()
    await screen.findByText('Datos del caso')
    expect(screen.queryByRole('link', { name: 'Editar' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Crear grafo' })).not.toBeInTheDocument()
  })
})

describe('permissions', () => {
  it('canEditCase y canManageCase', () => {
    expect(canEditCase({ my_role: null }, 'admin')).toBe(true)
    expect(canEditCase({ my_role: 'owner' }, 'auditor')).toBe(false)
    expect(canEditCase({ my_role: 'viewer' }, 'analyst')).toBe(false)
    expect(canManageCase({ my_role: 'editor' }, 'analyst')).toBe(false)
    expect(canManageCase({ my_role: null }, 'admin')).toBe(true)
  })
})
