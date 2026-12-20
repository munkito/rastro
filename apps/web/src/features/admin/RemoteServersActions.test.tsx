import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { RemoteServersPanel } from './RemoteServersPanel'
import { parse, server } from './remoteTestkit'
import type { Call } from './remoteTestkit'
import type { RemoteServer } from './remoteApi'

type Reply = { status?: number; body?: unknown }

function setup(list: RemoteServer[], replies: Record<string, Reply> = {}) {
  const calls: Call[] = []
  mockFetch((url, init) => {
    const method = init.method ?? 'GET'
    if (method !== 'GET') calls.push({ url, method, body: parse(init) })
    return replies[`${method} ${url}`] ?? (method === 'GET' ? { body: list } : { status: 204 })
  })
  return calls
}

describe('Leer manifiesto y probar', () => {
  it('muestra los transforms aceptados y un aviso por transform rechazado', async () => {
    const read = { ...server(), warnings: ["transform 'x' rechazado: active ausente", "transform 'y' rechazado: id repetido"] }
    setup([server()], { 'POST /api/admin/remote-servers/s1/manifest': { body: read } })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Leer manifiesto ejemplo/ }))
    const dlg = await screen.findByRole('dialog', { name: 'Manifiesto de ejemplo' })
    expect(within(dlg).getByRole('heading', { name: '1 transform aceptado' })).toBeInTheDocument()
    expect(within(dlg).getByText('Dominio a saludo')).toBeInTheDocument()
    expect(within(dlg).getByText('remote.ejemplo.dominio_a_saludo')).toBeInTheDocument()
    expect(within(dlg).getByRole('heading', { name: '2 avisos' })).toBeInTheDocument()
    expect(within(dlg).getByText("transform 'x' rechazado: active ausente")).toBeInTheDocument()
    await u.click(within(dlg).getByRole('button', { name: 'Cerrar' }))
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('422 manifest_rejected explica el motivo y conserva lo anterior', async () => {
    setup([server()], { 'POST /api/admin/remote-servers/s1/manifest': { status: 422, body: { detail: 'manifest_rejected', info: 'token del servidor remoto rechazado' } } })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Leer manifiesto ejemplo/ }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('El manifiesto no es válido')
    expect(alert).toHaveTextContent('token del servidor remoto rechazado')
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('Probar muestra el resultado correcto y el fallido', async () => {
    setup([server()], { 'POST /api/admin/remote-servers/s1/test': { body: { ok: true, status: 200, error: null, transforms: 2, warnings: [] } } })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Probar conexión ejemplo/ }))
    const dlg = await screen.findByRole('dialog', { name: 'Prueba de ejemplo' })
    expect(dlg).toHaveTextContent('El servidor responde. 2 transforms.')
  })
  it('Probar con fallo enseña el error y el estado', async () => {
    setup([server()], { 'POST /api/admin/remote-servers/s1/test': { body: { ok: false, status: 401, error: 'token del servidor remoto rechazado', transforms: 0 } } })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Probar conexión ejemplo/ }))
    const dlg = await screen.findByRole('dialog', { name: 'Prueba de ejemplo' })
    expect(within(dlg).getByRole('alert')).toHaveTextContent('No se pudo conectar con el servidor')
    expect(within(dlg).getByText('Detalles')).toBeInTheDocument()
    expect(within(dlg).getByRole('alert')).toHaveTextContent('token del servidor remoto rechazado')
    expect(dlg).toHaveTextContent('HTTP 401')
  })
})

describe('Lista de transforms TRX', () => {
  const trx = () => server({ id: 's2', name: 'trx1', kind: 'trx', manifest: { transforms: [{ id: 'invertir', trx_name: 'DominioAFraseInvertida' }] } })

  it('parte de la lista guardada y la envía tal cual', async () => {
    const calls = setup([trx()], { 'PUT /api/admin/remote-servers/s2/transforms': { body: trx() } })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Transforms TRX trx1/ }))
    const dlg = await screen.findByRole('dialog', { name: 'Transforms TRX de trx1' })
    const box = within(dlg).getByLabelText('Lista de transforms (JSON)') as HTMLTextAreaElement
    expect(JSON.parse(box.value)).toEqual([{ id: 'invertir', trx_name: 'DominioAFraseInvertida' }])
    await u.click(within(dlg).getByRole('button', { name: 'Guardar lista' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]).toMatchObject({ method: 'PUT', body: { transforms: [{ id: 'invertir', trx_name: 'DominioAFraseInvertida' }] } })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('un JSON roto se señala sin llamar a la API', async () => {
    const calls = setup([trx()])
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Transforms TRX trx1/ }))
    const dlg = await screen.findByRole('dialog')
    const box = within(dlg).getByLabelText('Lista de transforms (JSON)')
    await u.clear(box)
    await u.click(box)
    await u.paste('{ no es json')
    await u.click(within(dlg).getByRole('button', { name: 'Guardar lista' }))
    expect(within(dlg).getByText(/error de sintaxis/)).toBeInTheDocument()
    expect(box).toBeInvalid()
    expect(box).toHaveFocus()
    expect(calls).toHaveLength(0)
  })

  it('algo que no es una lista se rechaza', async () => {
    const calls = setup([trx()])
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Transforms TRX trx1/ }))
    const dlg = await screen.findByRole('dialog')
    const box = within(dlg).getByLabelText('Lista de transforms (JSON)')
    await u.clear(box)
    await u.click(box)
    await u.paste('{"a": 1}')
    await u.click(within(dlg).getByRole('button', { name: 'Guardar lista' }))
    expect(within(dlg).getByText('Debe ser una lista de transforms: [ … ].')).toBeInTheDocument()
    expect(calls).toHaveLength(0)
  })

  it('422 transforms_invalid lista cada transform con su motivo y deja el diálogo abierto', async () => {
    setup([trx()], {
      'PUT /api/admin/remote-servers/s2/transforms': {
        status: 422,
        body: { detail: 'transforms_invalid', info: ["transform 'invertir': trx_name inválido", "transform 'otro': falta active"] },
      },
    })
    const u = userEvent.setup()
    renderApp(<RemoteServersPanel />)
    await u.click(await screen.findByRole('button', { name: /Transforms TRX trx1/ }))
    const dlg = await screen.findByRole('dialog')
    await u.click(within(dlg).getByRole('button', { name: 'Guardar lista' }))
    const alert = await within(dlg).findByRole('alert')
    expect(alert).toHaveTextContent('El servidor ha rechazado la lista')
    expect(within(alert).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'Transform «invertir»: trx_name inválido',
      'Transform «otro»: falta active',
    ])
    expect(within(dlg).getByLabelText('Lista de transforms (JSON)')).toBeInvalid()
  })
})
