import { QueryClient } from '@tanstack/react-query'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { RemoteServersPanel } from './RemoteServersPanel'
import { parse, SECRET, server } from './remoteTestkit'
import type { Call } from './remoteTestkit'
import type { RemoteServer } from './remoteApi'

type Reply = { status?: number; body?: unknown }

function setup(initial: RemoteServer[], replies: Record<string, Reply | ((c: Call) => Reply)> = {}) {
  const calls: Call[] = []
  const state = { list: initial }
  mockFetch((url, init) => {
    const method = init.method ?? 'GET'
    const call = { url, method, body: parse(init) }
    if (method !== 'GET') calls.push(call)
    const r = replies[`${method} ${url}`]
    if (r) return typeof r === 'function' ? r(call) : r
    if (method === 'GET' && url === '/api/admin/remote-servers') return { body: state.list }
    return { status: 204 }
  })
  return { calls, state }
}

const openCreate = async (u: ReturnType<typeof userEvent.setup>) => {
  await u.click(await screen.findByRole('button', { name: /Añadir servidor/ }))
  return screen.findByRole('dialog', { name: 'Añadir servidor remoto' })
}

describe('Servidores remotos: lista', () => {
  it('muestra nombre, tipo, URL, interruptor, token, transforms y la última lectura con sus avisos', async () => {
    setup([
      server(),
      server({ id: 's2', name: 'trx1', kind: 'trx', has_token: false, transforms: [], manifest: null, manifest_read_at: null, manifest_error: null }),
      server({ id: 's3', name: 'roto', manifest_error: "transform 'x' rechazado: id repetido\ntransform 'y' rechazado: sin active" }),
    ])
    renderApp(<RemoteServersPanel />)
    const row = (await screen.findByText('ejemplo', { selector: '.font-medium' })).closest('tr')!
    expect(within(row).getByText('Rastro')).toBeInTheDocument()
    expect(within(row).getByText('https://remoto.example')).toBeInTheDocument()
    expect(within(row).getByRole('switch', { name: 'Activar el servidor ejemplo' })).toBeChecked()
    expect(within(row).getByText('Con token')).toBeInTheDocument()
    expect(within(row).getByText(/Leído el/)).toBeInTheDocument()
    const trx = screen.getByText('trx1', { selector: '.font-medium' }).closest('tr')!
    expect(within(trx).getByText('TRX')).toBeInTheDocument()
    expect(within(trx).getByText('Sin token')).toBeInTheDocument()
    expect(within(trx).getByText('Sin leer todavía')).toBeInTheDocument()
    const bad = screen.getByText('roto', { selector: '.font-medium' }).closest('tr')!
    expect(within(bad).getByText('2 avisos de la última lectura')).toBeInTheDocument()
    const items = within(bad).getAllByRole('listitem').map((li) => li.textContent)
    expect(items).toEqual(["transform 'x' rechazado: id repetido", "transform 'y' rechazado: sin active"])
  })

  it('TRX ofrece la lista de transforms en vez de «Leer manifiesto»', async () => {
    setup([server({ id: 's2', name: 'trx1', kind: 'trx' })])
    renderApp(<RemoteServersPanel />)
    const row = (await screen.findByText('trx1', { selector: '.font-medium' })).closest('tr')!
    expect(within(row).queryByRole('button', { name: /Leer manifiesto/ })).toBeNull()
    expect(within(row).getByRole('button', { name: /Transforms TRX trx1/ })).toBeInTheDocument()
  })

  it('el interruptor activa o desactiva sin tocar el token', async () => {
    const { calls } = setup([server()])
    renderApp(<RemoteServersPanel />)
    await userEvent.setup().click(await screen.findByRole('switch', { name: 'Activar el servidor ejemplo' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]).toMatchObject({ url: '/api/admin/remote-servers/s1', method: 'PATCH', body: { enabled: false } })
  })

  it('sin servidores lo dice, y un fallo de carga se explica', async () => {
    setup([])
    renderApp(<RemoteServersPanel />)
    expect(await screen.findByText(/Todavía no hay servidores remotos\. Pulsa «Añadir servidor»/)).toBeInTheDocument()
  })
  it('un error al cargar sale como alerta', async () => {
    setup([], { 'GET /api/admin/remote-servers': { status: 500, body: { detail: 'x' } } })
    renderApp(<RemoteServersPanel />)
    expect(await screen.findByRole('alert')).toBeInTheDocument()
  })
})

describe('Servidores remotos: alta', () => {
  it('valida nombre, URL y token antes de enviar', async () => {
    const { calls } = setup([])
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    const dlg = await openCreate(u)
    await u.type(within(dlg).getByLabelText(/^Nombre/), 'Mal Nombre')
    await u.type(within(dlg).getByLabelText(/^URL/), 'ftp://x')
    await u.type(within(dlg).getByLabelText(/^Token/), 'corto')
    await u.click(within(dlg).getByRole('button', { name: 'Añadir servidor' }))
    expect(within(dlg).getByText(/Usa solo minúsculas/)).toBeInTheDocument()
    expect(within(dlg).getByText(/La URL debe ser http o https/)).toBeInTheDocument()
    expect(within(dlg).getByText(/de 16 a 4.096 caracteres visibles/)).toBeInTheDocument()
    expect(within(dlg).getByLabelText(/^Nombre/)).toHaveFocus()
    expect(calls).toHaveLength(0)
  })

  it('el token es un campo de contraseña, obligatorio en Rastro y opcional en TRX', async () => {
    const { calls } = setup([], { 'POST /api/admin/remote-servers': { status: 201, body: server({ name: 'srv', kind: 'trx' }) } })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    const dlg = await openCreate(u)
    const token = within(dlg).getByLabelText(/^Token/)
    expect(token).toHaveAttribute('type', 'password')
    await u.type(within(dlg).getByLabelText(/^Nombre/), 'srv')
    await u.type(within(dlg).getByLabelText(/^URL/), 'https://h.example/rastro')
    await u.click(within(dlg).getByRole('button', { name: 'Añadir servidor' }))
    expect(within(dlg).getByText('Escribe el token del servidor.')).toBeInTheDocument()
    await u.selectOptions(within(dlg).getByLabelText('Tipo'), 'trx')
    expect(within(dlg).getByText(/Opcional en TRX/)).toBeInTheDocument()
    await u.click(within(dlg).getByRole('button', { name: 'Añadir servidor' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]!.body).toEqual({ name: 'srv', kind: 'trx', url: 'https://h.example/rastro' })
  })

  it('al guardar envía el token una vez y no queda en pantalla ni en ninguna caché', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const created = server({ name: 'nuevo' })
    const { calls, state } = setup([], { 'POST /api/admin/remote-servers': { status: 201, body: created } })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />, '/', qc)
    const dlg = await openCreate(u)
    await u.type(within(dlg).getByLabelText(/^Nombre/), 'nuevo')
    await u.type(within(dlg).getByLabelText(/^URL/), 'https://remoto.example')
    await u.type(within(dlg).getByLabelText(/^Token/), SECRET)
    state.list = [created]
    await u.click(within(dlg).getByRole('button', { name: 'Añadir servidor' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(calls[0]).toMatchObject({ method: 'POST', body: { name: 'nuevo', kind: 'rastro', url: 'https://remoto.example', token: SECRET } })
    expect(await screen.findByText('nuevo', { selector: '.font-medium' })).toBeInTheDocument()
    expect(document.body.innerHTML).not.toContain(SECRET)
    expect(JSON.stringify(qc.getQueryCache().getAll().map((q) => q.state.data))).not.toContain(SECRET)
    expect(JSON.stringify(qc.getMutationCache().getAll().map((m) => [m.state.variables, m.state.data]))).not.toContain(SECRET)
    // Al reabrir el alta, el campo está vacío.
    const again = await openCreate(u)
    expect(within(again).getByLabelText(/^Token/)).toHaveValue('')
  })

  it('409 name_taken se pega al campo nombre', async () => {
    setup([], { 'POST /api/admin/remote-servers': { status: 409, body: { detail: 'name_taken' } } })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    const dlg = await openCreate(u)
    await u.type(within(dlg).getByLabelText(/^Nombre/), 'dup')
    await u.type(within(dlg).getByLabelText(/^URL/), 'https://remoto.example')
    await u.type(within(dlg).getByLabelText(/^Token/), SECRET)
    await u.click(within(dlg).getByRole('button', { name: 'Añadir servidor' }))
    expect(await within(dlg).findByText('Ya hay un servidor con ese nombre.')).toBeInTheDocument()
    expect(within(dlg).getByLabelText(/^Nombre/)).toBeInvalid()
    expect(document.body.textContent).not.toContain(SECRET)
  })

  it('422 con campos nombra el que falla sin devolver lo enviado', async () => {
    setup([], { 'POST /api/admin/remote-servers': { status: 422, body: { detail: [{ loc: ['body', 'url'], msg: 'x' }] } } })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    const dlg = await openCreate(u)
    await u.type(within(dlg).getByLabelText(/^Nombre/), 'abc')
    await u.type(within(dlg).getByLabelText(/^URL/), 'https://remoto.example')
    await u.type(within(dlg).getByLabelText(/^Token/), SECRET)
    await u.click(within(dlg).getByRole('button', { name: 'Añadir servidor' }))
    expect(await within(dlg).findByText(/La URL debe ser http o https/)).toBeInTheDocument()
    expect(within(dlg).getByLabelText(/^URL/)).toBeInvalid()
  })

  it('Escape cierra el alta y el foco vuelve al botón', async () => {
    setup([])
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    const open = await screen.findByRole('button', { name: /Añadir servidor/ })
    await u.click(open)
    await u.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(open).toHaveFocus()
  })
})

describe('Servidores remotos: editar y borrar', () => {
  it('editar envía solo la URL si el token queda vacío, y el token nuevo si se escribe', async () => {
    const { calls } = setup([server()], { 'PATCH /api/admin/remote-servers/s1': { body: server() } })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Editar ejemplo/ }))
    let dlg = await screen.findByRole('dialog', { name: 'Editar servidor remoto' })
    expect(within(dlg).getByLabelText('Token nuevo')).toHaveValue('')
    expect(within(dlg).getByText(/Déjalo vacío para conservar el actual/)).toBeInTheDocument()
    const url = within(dlg).getByLabelText(/^URL/)
    await u.clear(url)
    await u.type(url, 'https://otro.example')
    await u.click(within(dlg).getByRole('button', { name: 'Guardar cambios' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]!.body).toEqual({ url: 'https://otro.example', enabled: true })

    await u.click(await screen.findByRole('button', { name: /Editar ejemplo/ }))
    dlg = await screen.findByRole('dialog', { name: 'Editar servidor remoto' })
    await u.type(within(dlg).getByLabelText('Token nuevo'), SECRET)
    await u.click(within(dlg).getByLabelText('Servidor activo'))
    await u.click(within(dlg).getByRole('button', { name: 'Guardar cambios' }))
    await waitFor(() => expect(calls).toHaveLength(2))
    expect(calls[1]!.body).toEqual({ url: 'https://remoto.example', enabled: false, token: SECRET })
  })

  it('borrar pide confirmación con el nombre y borra', async () => {
    const { calls } = setup([server()])
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Borrar ejemplo/ }))
    const dlg = await screen.findByRole('dialog', { name: 'Borrar servidor remoto' })
    expect(dlg).toHaveTextContent('«ejemplo»')
    expect(calls).toHaveLength(0)
    await u.click(within(dlg).getByRole('button', { name: 'Borrar servidor' }))
    await waitFor(() => expect(calls).toEqual([{ url: '/api/admin/remote-servers/s1', method: 'DELETE', body: undefined }]))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('cancelar no borra', async () => {
    const { calls } = setup([server()])
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Borrar ejemplo/ }))
    await u.click(await screen.findByRole('button', { name: 'Cancelar' }))
    expect(calls).toHaveLength(0)
  })
})
