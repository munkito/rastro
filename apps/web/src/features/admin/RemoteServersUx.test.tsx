import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { RemoteServersPanel } from './RemoteServersPanel'
import { lineCol, syntaxMessage } from './TrxTransformsDialog'
import i18n from '@/i18n'
import { SECRET, server } from './remoteTestkit'
import type { RemoteServer } from './remoteApi'

type Reply = { status?: number; body?: unknown }
function setup(list: RemoteServer[], replies: Record<string, Reply> = {}) {
  mockFetch((url, init) => replies[`${init.method ?? 'GET'} ${url}`] ?? ((init.method ?? 'GET') === 'GET' ? { body: list } : { status: 204 }))
}
const trx = () => server({ id: 's2', name: 'trx1', kind: 'trx', manifest: { transforms: [{ id: 'invertir', trx_name: 'X' }] } })

describe('Estados de carga de las acciones de fila', () => {
  it('al cerrar el resultado el foco vuelve al botón que lo lanzó', async () => {
    mockFetch((_u, init) => ((init.method ?? 'GET') === 'GET' ? { body: [server()] } : { body: { ok: true, status: 200, error: null, transforms: 1 } }))
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Probar conexión ejemplo/ }))
    const dlg = await screen.findByRole('dialog', { name: 'Prueba de ejemplo' })
    await u.click(within(dlg).getByRole('button', { name: 'Cerrar' }))
    await waitFor(() => expect(screen.getByRole('button', { name: /Probar conexión ejemplo/ })).toHaveFocus())
  })

  it('mientras se lee, el aviso lo dice y el resto de botones son aria-disabled (no disabled) y no actúan', async () => {
    let finish: () => void = () => {}
    const gate = new Promise<void>((r) => (finish = r))
    const fetchFn = mockFetch((_u, init) => ((init.method ?? 'GET') === 'GET' ? { body: [server()] } : { body: { ...server(), warnings: [] } }))
    // La respuesta del POST espera a `gate` para poder mirar el estado intermedio.
    const real = fetchFn.getMockImplementation()!
    fetchFn.mockImplementation(async (url, init) => {
      if ((init?.method ?? 'GET') === 'POST') await gate
      return real(url, init)
    })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Leer manifiesto ejemplo/ }))
    expect(await screen.findByText('Leyendo el manifiesto de ejemplo…')).toBeInTheDocument()
    const edit = screen.getByRole('button', { name: /Editar ejemplo/ })
    expect(edit).toHaveAttribute('aria-disabled', 'true')
    expect(edit).not.toBeDisabled()
    await u.click(edit)
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByRole('button', { name: /Leer manifiesto ejemplo/ })).toHaveAttribute('aria-busy', 'true')
    finish()
    expect(await screen.findByRole('dialog', { name: 'Manifiesto de ejemplo' })).toBeInTheDocument()
  })

  it('las tablas llevan data-label para verse como tarjetas en móvil', async () => {
    setup([server()])
    renderApp(<RemoteServersPanel />)
    const row = (await screen.findByText('ejemplo', { selector: '.font-medium' })).closest('tr')!
    expect([...row.querySelectorAll('td[data-label]')].map((td) => td.getAttribute('data-label'))).toEqual(['Nombre', 'URL', 'Activo', 'Token', 'Transforms', 'Manifiesto'])
    expect(row.closest('table')).toHaveClass('cards')
  })
})

describe('Guardado, errores y token', () => {
  it('tras crear dice cuál es el siguiente paso', async () => {
    setup([], { 'POST /api/admin/remote-servers': { status: 201, body: server({ name: 'nuevo' }) } })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Añadir servidor/ }))
    const dlg = await screen.findByRole('dialog')
    await u.type(within(dlg).getByLabelText(/^Nombre/), 'nuevo')
    await u.type(within(dlg).getByLabelText(/^URL/), 'https://remoto.example')
    await u.type(within(dlg).getByLabelText(/^Token/), SECRET)
    await u.click(within(dlg).getByRole('button', { name: 'Añadir servidor' }))
    expect(await screen.findByText(/Servidor «nuevo» guardado\. Siguiente paso: pulsa «Leer manifiesto»/)).toBeInTheDocument()
  })

  it('«Mostrar»/«Ocultar» alterna el campo del token mientras se escribe', async () => {
    setup([])
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Añadir servidor/ }))
    const dlg = await screen.findByRole('dialog')
    const token = within(dlg).getByLabelText(/^Token/)
    const toggle = within(dlg).getByRole('button', { name: 'Mostrar' })
    expect(toggle).toBeDisabled()
    await u.type(token, SECRET)
    expect(toggle).toHaveAttribute('aria-pressed', 'false')
    await u.click(toggle)
    expect(token).toHaveAttribute('type', 'text')
    expect(within(dlg).getByRole('button', { name: 'Ocultar' })).toHaveAttribute('aria-pressed', 'true')
    await u.click(within(dlg).getByRole('button', { name: 'Ocultar' }))
    expect(token).toHaveAttribute('type', 'password')
  })

  it('un 422 con motivo del servidor lo añade tras el texto del campo', async () => {
    setup([], { 'POST /api/admin/remote-servers': { status: 422, body: { detail: [{ loc: ['body', 'url'], msg: 'host no permitido' }] } } })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Añadir servidor/ }))
    const dlg = await screen.findByRole('dialog')
    await u.type(within(dlg).getByLabelText(/^Nombre/), 'abc')
    await u.type(within(dlg).getByLabelText(/^URL/), 'https://remoto.example')
    await u.type(within(dlg).getByLabelText(/^Token/), SECRET)
    await u.click(within(dlg).getByRole('button', { name: 'Añadir servidor' }))
    expect(await within(dlg).findByText(/\(host no permitido\)/)).toBeInTheDocument()
  })

  it('borrar un servidor de un paquete avisa de que solo se recupera reinstalándolo', async () => {
    setup([server({ package: 'acme' })])
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Borrar ejemplo/ }))
    expect(await screen.findByText(/solo se recupera reinstalando el paquete/)).toBeInTheDocument()
  })

  it('si la lista falla, «Reintentar» vuelve a pedirla', async () => {
    let fail = true
    mockFetch(() => (fail ? { status: 500, body: { detail: 'x' } } : { body: [server()] }))
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: 'Reintentar' }))
    fail = false
    await u.click(await screen.findByRole('button', { name: 'Reintentar' }))
    expect(await screen.findByText('ejemplo', { selector: '.font-medium' })).toBeInTheDocument()
  })
})

describe('Editor TRX', () => {
  it('señala el error de sintaxis del JSON', async () => {
    setup([trx()])
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Transforms TRX trx1/ }))
    const dlg = await screen.findByRole('dialog')
    const box = within(dlg).getByLabelText('Lista de transforms (JSON)')
    await u.clear(box)
    await u.click(box)
    await u.paste('[\n  {"id": }\n]')
    await u.click(within(dlg).getByRole('button', { name: 'Guardar lista' }))
    expect(await within(dlg).findByText(/error de sintaxis/)).toBeInTheDocument()
  })

  it('con cambios pide confirmación al cancelar; sin cambios cierra', async () => {
    setup([trx()])
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Transforms TRX trx1/ }))
    let dlg = await screen.findByRole('dialog')
    await u.click(within(dlg).getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    await u.click(await screen.findByRole('button', { name: /Transforms TRX trx1/ }))
    dlg = await screen.findByRole('dialog')
    await u.type(within(dlg).getByLabelText('Lista de transforms (JSON)'), ' ')
    await u.keyboard('{Escape}')
    expect(await within(dlg).findByText(/¿Descartar los cambios\?/)).toBeInTheDocument()
    await waitFor(() => expect(within(dlg).getByRole('button', { name: 'Seguir editando' })).toHaveFocus())
    await u.click(within(dlg).getByRole('button', { name: 'Seguir editando' }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    await u.click(within(dlg).getByRole('button', { name: 'Cancelar' }))
    await u.click(within(dlg).getByRole('button', { name: 'Descartar cambios' }))
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('«Restaurar ejemplo» sustituye el texto por la plantilla', async () => {
    setup([trx()])
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Transforms TRX trx1/ }))
    const dlg = await screen.findByRole('dialog')
    await u.click(within(dlg).getByRole('button', { name: 'Restaurar ejemplo' }))
    expect((within(dlg).getByLabelText('Lista de transforms (JSON)') as HTMLTextAreaElement).value).toContain('mi_transform')
  })

  it('los errores 422 quedan enlazados al campo con aria-describedby', async () => {
    setup([trx()], { 'PUT /api/admin/remote-servers/s2/transforms': { status: 422, body: { detail: 'transforms_invalid', info: ["transform 'a': mal"] } } })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Transforms TRX trx1/ }))
    const dlg = await screen.findByRole('dialog')
    await u.click(within(dlg).getByRole('button', { name: 'Guardar lista' }))
    const box = within(dlg).getByLabelText('Lista de transforms (JSON)')
    await waitFor(() => expect(box).toHaveAccessibleDescription(/Transform «a»: mal/))
    expect(box).toHaveFocus()
  })
})

describe('Mensaje de sintaxis', () => {
  it('calcula línea y columna desde la posición, o desde «line L column C»', () => {
    expect(lineCol('ab\ncd', 4)).toEqual({ line: 2, col: 2 })
    const t = i18n.t.bind(i18n)
    expect(syntaxMessage(t, 'Unexpected token } in JSON at position 4', 'ab\ncd')).toBe('Hay un error de sintaxis en la línea 2, columna 2.')
    expect(syntaxMessage(t, 'x (line 3 column 7)', '')).toBe('Hay un error de sintaxis en la línea 3, columna 7.')
    expect(syntaxMessage(t, 'is not valid JSON', '')).toMatch(/error de sintaxis en el JSON/)
  })
})
