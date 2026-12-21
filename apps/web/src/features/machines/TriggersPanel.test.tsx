import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderApp } from '@/test/utils'
import { transform, trigger } from './automationKit'
import { axeViolations, fakeServer } from './fakeServer'
import { summary } from './testkit'
import { TriggersPanel } from './TriggersPanel'

afterEach(() => vi.restoreAllMocks())

const PERSONAL = transform({ id: 'core.holehe.email', display_name: 'Cuentas del correo', personal_data: true })
const KEYED = transform({ id: 'core.vt.domain', display_name: 'VirusTotal del dominio', requires_api_key: 'virustotal' })
const PLAIN = transform({ id: 'core.dns.a', display_name: 'A Direcciones IPv4' })
const withTrigger = (run: string) => trigger({ triggers: [{ when: "entity.type == 'rastro.Domain'", run, limit: 12 }] })
// sin huella revisada no se activa: el detalle de la machine tiene que poder cargarse
const sha = { definition_sha256: 'c'.repeat(64) }
const base = {
  'GET /api/transforms': { body: [PERSONAL, KEYED, PLAIN] },
  'GET /api/machines': { body: [] },
  'GET /api/machines/core.watch_domains': { body: { ...summary({ ref: 'core.watch_domains', triggers: 1 }), yaml: '', problems: [], confirm_steps: [], disclaimers: [], ...sha } },
  'GET /api/machines/custom.2': { body: { ...summary({ ref: 'custom.2', triggers: 1 }), yaml: '', problems: [], confirm_steps: [], disclaimers: [], ...sha } },
}

describe('triggers del grafo', () => {
  it('lista la machine con su condición en llano, la expresión si no es de tipo y quién lo activó', async () => {
    fakeServer({
      ...base,
      'GET /api/graphs/g1/triggers': {
        body: [
          trigger({ enabled: true, enabled_by: { id: 'u2', username: 'luis' }, triggers: [{ when: "entity.type == 'rastro.Domain'", run: 'core.dns.a', limit: 50 }] }),
          trigger({ machine_ref: 'custom.2', display_name: 'Otra', triggers: [{ when: "entity.value.endsWith('.es')", run: 'core.dns.a', limit: null }] }),
        ],
      },
    })
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    expect(await screen.findByText('Vigilar dominios')).toBeInTheDocument()
    expect(screen.getByText('Cuando aparezca una entidad de tipo rastro.Domain')).toBeInTheDocument()
    expect(screen.getByText('Ejecuta A Direcciones IPv4 (hasta 50 resultados por entrada)')).toBeInTheDocument()
    expect(screen.getByText('Activado por luis')).toBeInTheDocument()
    expect(screen.getByText('Cuando aparezca una entidad que cumpla esta condición')).toBeInTheDocument()
    expect(screen.getByText("entity.value.endsWith('.es')").tagName).toBe('CODE')
    expect(screen.getByText('Ejecuta A Direcciones IPv4 (hasta 12 resultados por entrada)')).toBeInTheDocument()
    const on = screen.getByRole('switch', { name: 'Activar los triggers de Vigilar dominios' })
    expect(on).toBeChecked()
    expect(screen.getAllByText('Activo').length + screen.getAllByText('Inactivo').length).toBe(2)
  })

  it('activar uno que no gasta cuota ni datos personales va directo, sin confirmar', async () => {
    const srv = fakeServer({
      ...base,
      'GET /api/graphs/g1/triggers': { body: [withTrigger('core.dns.a')] },
      'PUT /api/graphs/g1/triggers/core.watch_domains': (c) => ({ body: { ...withTrigger('core.dns.a'), enabled: true, enabled_by: { id: 'u1', username: 'ana' }, confirmed: false, body: c.body } }),
    })
    const u = userEvent.setup()
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('switch', { name: /Activar los triggers de Vigilar/ }))
    await waitFor(() => expect(screen.getByRole('switch')).toBeChecked())
    expect(srv.sent('PUT')[0]!.body).toEqual({ enabled: true, confirm: false, definition_sha256: sha.definition_sha256 })
    expect(screen.queryByRole('group', { name: 'Confirma antes de activar' })).toBeNull()
    expect(screen.getByText('Activado por ana')).toBeInTheDocument()
  })

  it.each([
    [PERSONAL.id, 'trata datos personales'],
    [KEYED.id, 'gasta cuota de una clave'],
  ])('activar uno con %s pide confirmación en línea y envía confirm: true', async (run, reason) => {
    const srv = fakeServer({
      ...base,
      'GET /api/graphs/g1/triggers': { body: [withTrigger(run)] },
      'PUT /api/graphs/g1/triggers/core.watch_domains': { body: { ...withTrigger(run), enabled: true } },
    })
    const u = userEvent.setup()
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('switch'))
    const box = await screen.findByRole('group', { name: 'Confirma antes de activar' })
    expect(box).toHaveFocus()
    expect(within(box).getByText(reason)).toBeInTheDocument()
    expect(srv.sent('PUT')).toHaveLength(0) // nada se guarda hasta confirmar
    expect(screen.getByRole('switch')).not.toBeChecked()
    await u.click(within(box).getByRole('button', { name: 'Activar con confirmación' }))
    await waitFor(() => expect(screen.getByRole('switch')).toBeChecked())
    expect(srv.sent('PUT')[0]!.body).toEqual({ enabled: true, confirm: true, definition_sha256: sha.definition_sha256 })
    expect(screen.queryByRole('group', { name: 'Confirma antes de activar' })).toBeNull()
  })

  it('cancelar la confirmación no activa nada, y desactivar no pide confirmar', async () => {
    const srv = fakeServer({
      ...base,
      'GET /api/graphs/g1/triggers': { body: [withTrigger(PERSONAL.id)] },
      'PUT /api/graphs/g1/triggers/core.watch_domains': { body: { ...withTrigger(PERSONAL.id), enabled: false } },
    })
    const u = userEvent.setup()
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('switch'))
    await u.click(within(await screen.findByRole('group', { name: 'Confirma antes de activar' })).getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByRole('group', { name: 'Confirma antes de activar' })).toBeNull()
    expect(srv.sent('PUT')).toHaveLength(0)
  })

  it('si el servidor pide confirmación (428) aunque la interfaz no la esperaba, la muestra con sus motivos', async () => {
    let n = 0
    const srv = fakeServer({
      ...base,
      'GET /api/graphs/g1/triggers': { body: [withTrigger('core.dns.a')] },
      'PUT /api/graphs/g1/triggers/core.watch_domains': () =>
        ++n === 1 ? { status: 428, body: { detail: 'confirmation_required', reasons: ['personal_data'] } } : { body: { ...withTrigger('core.dns.a'), enabled: true } },
    })
    const u = userEvent.setup()
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('switch'))
    const box = await screen.findByRole('group', { name: 'Confirma antes de activar' })
    expect(within(box).getByText('trata datos personales')).toBeInTheDocument()
    await u.click(within(box).getByRole('button', { name: 'Activar con confirmación' }))
    await waitFor(() => expect(srv.sent('PUT')).toHaveLength(2))
    expect(srv.sent('PUT')[1]!.body).toEqual({ enabled: true, confirm: true, definition_sha256: sha.definition_sha256 })
  })

  it('un 428 de avisos muestra sus textos y reenvía con disclaimers_accepted', async () => {
    let n = 0
    const srv = fakeServer({
      ...base,
      'GET /api/graphs/g1/triggers': { body: [withTrigger('core.dns.a')] },
      'PUT /api/graphs/g1/triggers/core.watch_domains': () =>
        ++n === 1 ? { status: 428, body: { detail: 'disclaimer_required', disclaimers: [{ transform: 'core.dns.a', text: 'Condiciones del DNS' }] } } : { body: { ...withTrigger('core.dns.a'), enabled: true } },
    })
    const u = userEvent.setup()
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('switch'))
    const box = await screen.findByRole('group', { name: 'Acepta los avisos de las fuentes' })
    expect(within(box).getByText('Condiciones del DNS')).toBeInTheDocument()
    expect(within(box).getByRole('button', { name: 'Activar con confirmación' })).toBeDisabled()
    await u.click(within(box).getByRole('checkbox'))
    await u.click(within(box).getByRole('button', { name: 'Activar con confirmación' }))
    await waitFor(() => expect(srv.sent('PUT')).toHaveLength(2))
    expect(srv.sent('PUT')[1]!.body).toEqual({ enabled: true, confirm: true, definition_sha256: sha.definition_sha256, disclaimers_accepted: true })
  })

  it('muestra los errores en llano: sin base jurídica, avisos por aceptar', async () => {
    fakeServer({
      ...base,
      'GET /api/graphs/g1/triggers': { body: [withTrigger('core.dns.a')] },
      'PUT /api/graphs/g1/triggers/core.watch_domains': { status: 403, body: { detail: 'legal_basis_required' } },
    })
    const u = userEvent.setup()
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('switch'))
    expect(await screen.findByRole('alert')).toHaveTextContent('Actualiza la base jurídica del caso')
  })

  it('con el interruptor global apagado avisa; también tras guardar', async () => {
    fakeServer({
      ...base,
      'GET /api/graphs/g1/triggers': { body: [withTrigger('core.dns.a')] },
      'PUT /api/graphs/g1/triggers/core.watch_domains': { body: { ...withTrigger('core.dns.a'), enabled: true, globally_disabled: true } },
    })
    const u = userEvent.setup()
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('switch'))
    expect(await screen.findByText(/Un administrador ha pausado los triggers/)).toBeInTheDocument()
  })

  it('un trigger desactivado por perder el acceso lo explica', async () => {
    fakeServer({ ...base, 'GET /api/graphs/g1/triggers': { body: [trigger({ disabled_reason: 'access_lost' })] } })
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    expect(await screen.findByText(/quien lo activó ya no puede escribir en el caso/)).toBeInTheDocument()
  })

  it('una machine con triggers que el servidor no devuelve sale como inactiva', async () => {
    fakeServer({ ...base, 'GET /api/graphs/g1/triggers': { body: [] }, 'GET /api/machines': { body: [summary({ ref: 'core.x', display_name: 'Sin activar', triggers: 2 }), summary({ ref: 'core.y', display_name: 'Sin triggers' })] } })
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    expect(await screen.findByText('Sin activar')).toBeInTheDocument()
    expect(screen.queryByText('Sin triggers')).toBeNull()
    expect(screen.getByRole('switch')).not.toBeChecked()
  })

  it('en modo lectura se ve pero el interruptor está deshabilitado', async () => {
    fakeServer({ ...base, 'GET /api/graphs/g1/triggers': { body: [trigger({ enabled: true })] } })
    renderApp(<TriggersPanel graphId="g1" readOnly />)
    expect(await screen.findByRole('switch')).toBeDisabled()
    expect(screen.getByText(/modo lectura/)).toBeInTheDocument()
  })

  it('sin triggers lo dice, y un fallo de carga deja reintentar', async () => {
    fakeServer({ ...base, 'GET /api/graphs/g1/triggers': { body: [] } })
    const { unmount } = renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    expect(await screen.findByText('Ninguna machine declara triggers.')).toBeInTheDocument()
    unmount()
    fakeServer({ ...base, 'GET /api/graphs/g1/triggers': { status: 500, body: { detail: 'x' } } })
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    expect(await screen.findByRole('button', { name: 'Reintentar' })).toBeInTheDocument()
  })

  it('con el teclado: Espacio en el interruptor activa y la confirmación recibe el foco', async () => {
    fakeServer({ ...base, 'GET /api/graphs/g1/triggers': { body: [withTrigger(PERSONAL.id)] } })
    const u = userEvent.setup()
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    const sw = await screen.findByRole('switch')
    await u.tab()
    expect(sw).toHaveFocus()
    await u.keyboard(' ')
    expect(await screen.findByRole('group', { name: 'Confirma antes de activar' })).toHaveFocus()
    await u.tab()
    expect(screen.getByRole('button', { name: 'Cancelar' })).toHaveFocus()
  })

  it('manda la huella revisada y, si la machine cambió (409), lo dice, recarga y descarta la confirmación', async () => {
    let lists = 0
    const srv = fakeServer({
      ...base,
      'GET /api/graphs/g1/triggers': () => {
        lists += 1
        return { body: [{ ...withTrigger(PERSONAL.id), definition_sha256: (lists === 1 ? 'a' : 'b').repeat(64) }] }
      },
      'PUT /api/graphs/g1/triggers/core.watch_domains': { status: 409, body: { detail: 'machine_changed', definition_sha256: 'b'.repeat(64) } },
    })
    const u = userEvent.setup()
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('switch'))
    const box = await screen.findByRole('group', { name: 'Confirma antes de activar' })
    await u.click(within(box).getByRole('button', { name: 'Activar con confirmación' }))
    expect(await screen.findByText(/La machine ha cambiado mientras la revisabas/)).toBeInTheDocument()
    expect(srv.sent('PUT')[0]!.body).toMatchObject({ enabled: true, confirm: true, definition_sha256: 'a'.repeat(64) })
    expect(screen.queryByRole('group', { name: 'Confirma antes de activar' })).toBeNull()
    expect(screen.getByRole('switch')).not.toBeChecked()
    await waitFor(() => expect(lists).toBe(2))
    // la segunda vez manda la huella nueva, ya recargada
    await u.click(screen.getByRole('switch'))
    await u.click(within(await screen.findByRole('group', { name: 'Confirma antes de activar' })).getByRole('button', { name: 'Activar con confirmación' }))
    await waitFor(() => expect(srv.sent('PUT')).toHaveLength(2))
    expect(srv.sent('PUT')[1]!.body).toMatchObject({ definition_sha256: 'b'.repeat(64) })
  })

  it('sin fila en el servidor, la huella sale del detalle de la machine', async () => {
    const srv = fakeServer({
      ...base,
      'GET /api/graphs/g1/triggers': { body: [] },
      'GET /api/machines': { body: [summary({ ref: 'core.watch_domains', triggers: 1 })] },
      'GET /api/machines/core.watch_domains': { body: { ...summary({ ref: 'core.watch_domains', triggers: 1 }), yaml: '', problems: [], confirm_steps: [], disclaimers: [], definition_sha256: 'c'.repeat(64) } },
      'PUT /api/graphs/g1/triggers/core.watch_domains': { body: { ...withTrigger('core.dns.a'), enabled: true } },
    })
    const u = userEvent.setup()
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('switch'))
    await waitFor(() => expect(srv.sent('PUT')).toHaveLength(1))
    expect(srv.sent('PUT')[0]!.body).toMatchObject({ definition_sha256: 'c'.repeat(64) })
  })

  it('si no se puede obtener la huella de la machine, avisa y no activa', async () => {
    const srv = fakeServer({
      ...base,
      'GET /api/graphs/g1/triggers': { body: [] },
      'GET /api/machines': { body: [summary({ ref: 'core.watch_domains', triggers: 1 })] },
      'GET /api/machines/core.watch_domains': { status: 500, body: { detail: 'boom' } },
      'PUT /api/graphs/g1/triggers/core.watch_domains': { body: { ...withTrigger('core.dns.a'), enabled: true } },
    })
    const u = userEvent.setup()
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    await u.click(await screen.findByRole('switch'))
    expect(await screen.findByRole('alert')).toHaveTextContent('No se ha podido completar la acción')
    expect(srv.sent('PUT')).toHaveLength(0)
    expect(screen.getByRole('switch')).not.toBeDisabled()
  })

  it('axe no encuentra fallos, ni con la confirmación abierta', async () => {
    fakeServer({ ...base, 'GET /api/graphs/g1/triggers': { body: [withTrigger(PERSONAL.id), trigger({ machine_ref: 'c.2', display_name: 'Otra', disabled_reason: 'machine_missing' })] } })
    const u = userEvent.setup()
    renderApp(<TriggersPanel graphId="g1" readOnly={false} />)
    await screen.findByText('Otra')
    expect(await axeViolations()).toEqual([])
    await u.click(screen.getAllByRole('switch')[0]!)
    await screen.findByRole('group', { name: 'Confirma antes de activar' })
    expect(await axeViolations()).toEqual([])
  })
})
