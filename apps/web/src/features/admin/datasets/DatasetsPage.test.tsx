import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axeViolations, fakeServer } from '@/features/machines/fakeServer'
import { renderApp } from '@/test/utils'
import { DatasetsPage } from './DatasetsPage'
import { BORME, BOE, EU, dataset, list } from './testkit'

afterEach(() => vi.restoreAllMocks())
const U = '/api/admin/datasets'
const rowOf = (name: string) => screen.getByText(name).closest('tr')!

describe('Conjuntos de datos: tabla', () => {
  it('pinta estado con icono y texto, fechas con la absoluta, miles, licencia y atribución, y pasa axe', async () => {
    fakeServer({ [`GET ${U}`]: { body: list([dataset(), BOE, BORME, EU]) } })
    renderApp(<DatasetsPage />)
    expect(await screen.findByRole('heading', { level: 1, name: 'Conjuntos de datos' })).toBeInTheDocument()
    expect(screen.getByText(/sin mandar tus datos a la fuente/)).toBeInTheDocument()
    await screen.findByText('Nodos de salida de Tor')
    const tor = rowOf('Nodos de salida de Tor')
    expect(within(tor).getByText('Al día')).toBeInTheDocument()
    expect(within(tor).getByText('infra.tor_exits')).toHaveClass('font-mono')
    expect(within(tor).getByText('CC0')).toBeInTheDocument()
    expect(tor.querySelector('time[title]')).not.toBeNull()
    const boe = rowOf('Sumarios del BOE')
    expect(within(boe).getByText('Desactualizado')).toBeInTheDocument()
    expect(within(boe).getByText(/12\.?345/)).toBeInTheDocument()
    expect(within(boe).getByText('Agencia Estatal Boletín Oficial del Estado')).toBeInTheDocument()
    expect(within(boe).getByText(/85 con datos, 4 vacíos, 1 con error/)).toBeInTheDocument()
    expect(within(rowOf('BORME')).getByText('Apagado', { selector: 'span.inline-flex' })).toBeInTheDocument()
    expect(within(rowOf('Sanciones de la UE')).getByText('Error')).toBeInTheDocument()
    expect(await axeViolations()).toEqual([])
  })

  it('el error guardado sale bajo la fila con la acción que lo arregla', async () => {
    fakeServer({ [`GET ${U}`]: { body: list([EU]) } })
    renderApp(<DatasetsPage />)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('La UE cambió el token público')
    expect(alert).toHaveTextContent(/Actualizar ahora/)
  })

  it('avisa si falta RASTRO_CONTACT_EMAIL nombrando las fuentes, y no si está puesto', async () => {
    const sources = [{ id: 'registries.sec', name: 'SEC EDGAR' }, { id: 'registries.nominatim', name: 'Nominatim' }]
    fakeServer({ [`GET ${U}`]: { body: list([dataset()], { contact_email: { set: false, invalid: false, sources } }) } })
    const { unmount } = renderApp(<DatasetsPage />)
    expect(await screen.findByText('Falta RASTRO_CONTACT_EMAIL')).toBeInTheDocument()
    expect(screen.getByText(/SEC EDGAR, Nominatim/)).toBeInTheDocument()
    unmount()
    fakeServer({ [`GET ${U}`]: { body: list([dataset()], { contact_email: { set: true, invalid: true, sources } }) } })
    const again = renderApp(<DatasetsPage />)
    expect(await screen.findByText(/no es un correo válido/)).toBeInTheDocument()
    again.unmount()
    fakeServer({ [`GET ${U}`]: { body: list([dataset()], { contact_email: { set: true, invalid: false, sources } }) } })
    renderApp(<DatasetsPage />)
    await screen.findByText('Nodos de salida de Tor')
    expect(screen.queryByText(/RASTRO_CONTACT_EMAIL/)).toBeNull()
  })

  it('con los conjuntos apagados en el servidor lo explica', async () => {
    fakeServer({ [`GET ${U}`]: { body: list([dataset({ state: 'off' })], { datasets_enabled: false }) } })
    renderApp(<DatasetsPage />)
    expect(await screen.findByText(/RASTRO_DATASETS=off/)).toBeInTheDocument()
  })
})

describe('Conjuntos de datos: actualizar', () => {
  it('encola y lo dice; un 409 o 429 se explica en línea', async () => {
    const replies = [{ status: 202, body: { queued: true } }, { status: 409, body: { detail: 'dataset_off', reason: 'switched_off' } }, { status: 429, body: { detail: 'refresh_too_soon', retry_after: 42 } }, { status: 409, body: { detail: 'contact_email_missing' } }]
    const srv = fakeServer({ [`GET ${U}`]: { body: list([dataset()]) }, [`POST ${U}/infra.tor_exits/refresh`]: () => replies.shift()! })
    renderApp(<DatasetsPage />)
    const u = userEvent.setup()
    const btn = await screen.findByRole('button', { name: /Actualizar ahora/ })
    await u.click(btn)
    expect(await screen.findByText(/Actualización en cola/)).toBeInTheDocument()
    expect(srv.sent('POST').length).toBe(1)
    await u.click(btn)
    expect(await screen.findByText(/está apagado: enciéndelo/)).toBeInTheDocument()
    await u.click(btn)
    expect(await screen.findByText(/Espera 42 s/)).toBeInTheDocument()
    await u.click(btn)
    expect(await screen.findByText(/exige un correo de contacto/)).toBeInTheDocument()
  })
})

describe('Conjuntos de datos: vaciar', () => {
  it('pide confirmación nombrando el conjunto y los registros, el foco empieza en Cancelar y vuelve al botón', async () => {
    let cleared = false
    const srv = fakeServer({
      [`GET ${U}`]: () => ({ body: list([cleared ? dataset({ state: 'never', records: 0 }) : dataset()]) }),
      [`POST ${U}/infra.tor_exits/clear`]: () => ((cleared = true), { body: { cleared: 1987 } }),
    })
    renderApp(<DatasetsPage />)
    const u = userEvent.setup()
    const open = await screen.findByRole('button', { name: /Vaciar: Nodos de salida de Tor/ })
    await u.click(open)
    const dlg = screen.getByRole('dialog', { name: /Vaciar «Nodos de salida de Tor»/ })
    expect(dlg).toHaveTextContent(/1\.?987 registros/)
    expect(within(dlg).getByRole('button', { name: 'Cancelar' })).toHaveFocus()
    expect(srv.sent('POST')).toHaveLength(0)
    await u.keyboard('{Escape}')
    expect(open).toHaveFocus()
    await u.click(open)
    await u.click(screen.getByRole('button', { name: 'Vaciar conjunto' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(srv.sent('POST')).toHaveLength(1)
    expect(await screen.findByText('Sin descargar')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Vaciar: Nodos de salida de Tor/ })).toHaveFocus()
  })

  it('un 409 dataset_running se explica dentro del diálogo', async () => {
    fakeServer({ [`GET ${U}`]: { body: list([dataset()]) }, [`POST ${U}/infra.tor_exits/clear`]: { status: 409, body: { detail: 'dataset_running' } } })
    renderApp(<DatasetsPage />)
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: /Vaciar:/ }))
    await u.click(screen.getByRole('button', { name: 'Vaciar conjunto' }))
    expect(await screen.findByText('Ya se está actualizando.')).toBeInTheDocument()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })
})

describe('Conjuntos de datos: ajustes e interruptor', () => {
  it('edita el token como texto visible y manda solo lo cambiado', async () => {
    const srv = fakeServer({ [`GET ${U}`]: { body: list([EU]) }, [`PATCH ${U}/sanctions.eu`]: { body: EU } })
    renderApp(<DatasetsPage />)
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: /Ajustes: Sanciones de la UE/ }))
    const field = screen.getByRole('textbox', { name: 'token' })
    expect(field).toHaveValue('abc')
    expect(field).toHaveClass('font-mono')
    await u.clear(field)
    await u.type(field, 'nuevo-token')
    await u.click(screen.getByRole('button', { name: 'Guardar cambios' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(srv.sent('PATCH')[0]?.body).toEqual({ settings: { token: 'nuevo-token' } })
  })

  it('un entero inválido no sale y un invalid_setting del servidor marca el campo', async () => {
    fakeServer({ [`GET ${U}`]: { body: list([BOE]) }, [`PATCH ${U}/registries.boe`]: { status: 422, body: { detail: 'invalid_setting', setting: 'backfill_days' } } })
    renderApp(<DatasetsPage />)
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: /Ajustes: Sumarios/ }))
    const field = screen.getByRole('textbox', { name: 'backfill_days' })
    await u.clear(field)
    await u.type(field, '1.5')
    await u.click(screen.getByRole('button', { name: 'Guardar cambios' }))
    expect(await screen.findByText('Valor no válido para este ajuste.')).toBeInTheDocument()
    await u.clear(field)
    await u.type(field, '9999')
    await u.click(screen.getByRole('button', { name: 'Guardar cambios' }))
    await waitFor(() => expect(field).toHaveAttribute('aria-invalid', 'true'))
  })

  it('encender un conjunto con interruptor avisa de los datos personales y no manda nada hasta confirmar', async () => {
    const srv = fakeServer({ [`GET ${U}`]: { body: list([BORME]) }, [`PATCH ${U}/registries.borme`]: { body: { ...BORME, enabled: true, state: 'never' } } })
    renderApp(<DatasetsPage />)
    const u = userEvent.setup()
    await u.click(await screen.findByRole('switch', { name: /Encendido: BORME/ }))
    const dlg = screen.getByRole('dialog', { name: /Encender «BORME»/ })
    expect(dlg).toHaveTextContent(/datos personales/)
    expect(srv.sent('PATCH')).toHaveLength(0)
    await u.click(within(dlg).getByRole('button', { name: 'Encender' }))
    await waitFor(() => expect(srv.sent('PATCH')).toHaveLength(1))
    expect(srv.sent('PATCH')[0]?.body).toEqual({ enabled: true })
  })

  it('los que no tienen interruptor propio no lo muestran', async () => {
    fakeServer({ [`GET ${U}`]: { body: list([dataset()]) } })
    renderApp(<DatasetsPage />)
    await screen.findByText('Nodos de salida de Tor')
    expect(screen.queryByRole('switch')).toBeNull()
  })
})
