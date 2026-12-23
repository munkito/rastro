import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { App } from '@/app/App'
import { axeViolations, fakeServer, me } from '@/features/machines/fakeServer'
import { renderApp } from '@/test/utils'
import { AutomationPage } from './AutomationPage'

const routes = {
  'GET /api/admin/machines/settings': { body: { triggers_enabled: true, triggers_per_graph_hour: null, schedules_enabled: true, env: { triggers: true, schedules: true, triggers_per_graph_hour: 200 }, effective: { triggers: true, schedules: true, triggers_per_graph_hour: 200 }, updated_by: null, updated_at: null } },
  'GET /api/admin/webhooks': { body: [] },
  'GET /api/notifications': { body: { items: [], unread: 0 } },
}

describe('Administración › Automatización', () => {
  it('«Límites» por defecto, «Webhooks» con la pestaña y con ?tab=; flechas entre pestañas', async () => {
    fakeServer(routes)
    const u = userEvent.setup()
    renderApp(<AutomationPage />, '/admin/automation')
    expect(await screen.findByRole('heading', { level: 1, name: 'Automatización' })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Límites' })).toHaveAttribute('aria-selected', 'true')
    await screen.findByRole('switch', { name: 'Triggers activados' })
    screen.getByRole('tab', { name: 'Límites' }).focus()
    await u.keyboard('{ArrowRight}')
    expect(screen.getByRole('tab', { name: 'Webhooks' })).toHaveFocus()
    expect(await screen.findByText('No hay webhooks todavía.')).toBeInTheDocument()
  })

  it('abre en Webhooks con ?tab=webhooks, y axe no encuentra fallos', async () => {
    fakeServer(routes)
    renderApp(<AutomationPage />, '/admin/automation?tab=webhooks')
    await screen.findByText('No hay webhooks todavía.')
    expect(await axeViolations()).toEqual([])
  })

  it('un administrador la ve en la barra y entra; un analista ni el enlace ni la página', async () => {
    fakeServer({ ...routes, 'GET /api/auth/me': { body: me('admin', 'root') }, 'GET /api/cases': { body: [] } })
    const admin = renderApp(<App />, '/admin/automation')
    expect(await screen.findByRole('heading', { level: 1, name: 'Automatización' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Administración' }))
    expect(screen.getByRole('link', { name: 'Automatización' })).toHaveAttribute('href', '/admin/automation')
    admin.unmount()
    fakeServer({ ...routes, 'GET /api/auth/me': { body: me('analyst') }, 'GET /api/cases': { body: [] } })
    renderApp(<App />, '/admin/automation')
    expect(await screen.findByRole('heading', { level: 1, name: 'Casos' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Automatización' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Administración' })).toBeNull()
  })
})
