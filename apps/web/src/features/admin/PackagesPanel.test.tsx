import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { PackagesPanel } from './PackagesPanel'
import type { PackageInfo } from './packagesApi'
import type { Call } from './remoteTestkit'

const SHA = 'a1b2c3d4e5f60718293a4b5c6d7e8f90112233445566778899aabbccddeeff00'
const builtin: PackageInfo = {
  id: 'core', name: 'Rastro core', version: '1.0.0', source: 'builtin', url: null, signer: null, signed: null, sha256: null, bytes: null,
  types: 48, type_ids: null, terms_accepted: null, disclaimer: null, servers: [], installed_at: null, broken: null,
}
const acme: PackageInfo = {
  ...builtin, id: 'acme', name: 'Paquete Acme', version: '1.2.0', source: 'upload', signer: 'ed25519:3f2a9c0011223344', signed: true, sha256: SHA, bytes: 1834,
  types: 2, type_ids: ['acme.Widget'], terms_accepted: true, installed_at: '2026-12-20T12:00:00+00:00',
  servers: [{ id: 'x', name: 'acme_trx', kind: 'trx', url: 'https://t.example', enabled: true, has_token: false, transforms: 1 }],
}
const loose: PackageInfo = { ...acme, id: 'suelto', name: 'Suelto', signer: null, signed: false, source: 'url', url: 'https://p.example/s.zip', servers: [], broken: ['falta icons/a.svg'] }

type Reply = { status?: number; body?: unknown }
function setup(list: PackageInfo[], replies: Record<string, Reply | ((c: Call) => Reply)> = {}) {
  const calls: Call[] = []
  mockFetch((url, init) => {
    const method = init.method ?? 'GET'
    const call = { url, method, body: init.body }
    if (method !== 'GET') calls.push(call)
    const r = replies[`${method} ${url}`]
    if (r) return typeof r === 'function' ? r(call) : r
    return method === 'GET' ? { body: { packages: list, trusted_keys: 1, generation: 1 } } : { status: 204 }
  })
  return calls
}
const form = (c: Call) => c.body as FormData
const zip = new File(['PK'], 'acme-1.0.0.zip', { type: 'application/zip' })

describe('Paquetes: lista', () => {
  it('muestra incluido e instalado con firma, SHA-256 corto, tipos, servidores y estado roto', async () => {
    setup([builtin, acme, loose])
    renderApp(<PackagesPanel />)
    const row = (await screen.findByText('Paquete Acme')).closest('tr')!
    expect(within(row).getByText('1.2.0')).toBeInTheDocument()
    expect(within(row).getByText('Subido')).toBeInTheDocument()
    expect(within(row).getByText('ed25519:3f2a9c0011223344')).toBeInTheDocument()
    expect(within(row).getByText(SHA.slice(0, 12))).toBeInTheDocument()
    expect(within(row).getByText('2')).toBeInTheDocument()
    expect(within(row).getByText('acme_trx')).toBeInTheDocument()
    const core = screen.getByText('Rastro core').closest('tr')!
    expect(within(core).getByText('Incluido')).toBeInTheDocument()
    expect(within(core).queryByRole('button')).toBeNull()
    const bad = screen.getByText('Suelto').closest('tr')!
    expect(within(bad).getByText('sin firma')).toBeInTheDocument()
    expect(within(bad).getByText('No carga')).toBeInTheDocument()
    expect(within(bad).getByText('falta icons/a.svg')).toBeInTheDocument()
  })
})

describe('Paquetes: instalar', () => {
  const open = async (u: ReturnType<typeof userEvent.setup>) => {
    await u.click(await screen.findByRole('button', { name: /Instalar paquete/ }))
    return screen.findByRole('dialog', { name: 'Instalar paquete' })
  }

  it('«Instalar sin firma» viene sin marcar y avisa del riesgo', async () => {
    setup([builtin])
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    const dlg = await open(u)
    const box = within(dlg).getByRole('checkbox', { name: 'Instalar sin firma' })
    expect(box).not.toBeChecked()
    expect(box).toHaveAccessibleDescription(/Riesgo: sin firma/)
  })

  it('subir un .zip con su firma envía el formulario y avisa al terminar', async () => {
    const calls = setup([builtin], { 'POST /api/admin/packages': { status: 201, body: acme } })
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    const dlg = await open(u)
    await u.upload(within(dlg).getByLabelText(/Fichero .zip/), zip)
    await u.upload(within(dlg).getByLabelText(/Firma \(.sig\)/), new File(['sig'], 'acme.zip.sig'))
    await u.click(within(dlg).getByRole('button', { name: 'Instalar' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    const f = form(calls[0]!)
    expect((f.get('file') as File).name).toBe('acme-1.0.0.zip')
    expect((f.get('sig') as File).name).toBe('acme.zip.sig')
    expect(f.get('accept_terms')).toBe('false')
    expect(f.get('allow_unsigned')).toBe('false')
    expect(await screen.findByText('Paquete «Paquete Acme» instalado.')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('sin fichero lo pide y no llama a la API', async () => {
    const calls = setup([builtin])
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    const dlg = await open(u)
    await u.click(within(dlg).getByRole('button', { name: 'Instalar' }))
    expect(within(dlg).getByText('Elige el fichero .zip del paquete.')).toBeInTheDocument()
    expect(within(dlg).getByLabelText(/Fichero .zip/)).toBeInvalid()
    expect(calls).toHaveLength(0)
  })

  it('desde URL envía la URL y la de la firma, con allow_unsigned si se marca', async () => {
    const calls = setup([builtin], { 'POST /api/admin/packages/from-url': { status: 201, body: acme } })
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    const dlg = await open(u)
    await u.click(within(dlg).getByRole('radio', { name: 'Desde una URL' }))
    await u.click(within(dlg).getByRole('button', { name: 'Instalar' }))
    expect(within(dlg).getByText('Escribe la URL del paquete.')).toBeInTheDocument()
    await u.type(within(dlg).getByLabelText(/^URL del .zip/), 'https://p.example/a.zip')
    await u.type(within(dlg).getByLabelText(/^URL de la firma/), 'https://p.example/a.zip.sig')
    await u.click(within(dlg).getByRole('checkbox', { name: 'Instalar sin firma' }))
    await u.click(within(dlg).getByRole('button', { name: 'Instalar sin firma' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(JSON.parse(String(calls[0]!.body))).toEqual({ url: 'https://p.example/a.zip', sig_url: 'https://p.example/a.zip.sig', accept_terms: false, allow_unsigned: true })
  })

  it('422 con términos los muestra y exige «Acepto los términos» antes de reintentar', async () => {
    let n = 0
    const calls = setup([builtin], {
      'POST /api/admin/packages': (c) => {
        n += 1
        const accepted = (c.body as FormData).get('accept_terms') === 'true'
        return accepted
          ? { status: 201, body: acme }
          : { status: 422, body: { detail: 'terms_not_accepted', info: 'x', terms: { disclaimer: 'Uso solo con autorización del titular.', sources: [{ id: 'shodan', license: 'Comercial', docs_url: 'https://docs.example/shodan' }] } } }
      },
    })
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    const dlg = await open(u)
    await u.upload(within(dlg).getByLabelText(/Fichero .zip/), zip)
    await u.click(within(dlg).getByRole('button', { name: 'Instalar' }))
    expect(await within(dlg).findByRole('heading', { name: 'Términos del paquete' })).toBeInTheDocument()
    expect(within(dlg).getByText('Uso solo con autorización del titular.')).toBeInTheDocument()
    expect(within(dlg).getByText(/licencia Comercial/)).toBeInTheDocument()
    expect(within(dlg).getByRole('link', { name: /Documentación shodan/ })).toHaveAttribute('href', 'https://docs.example/shodan')
    expect(within(dlg).queryByRole('alert')).toBeNull()
    // Reintentar sin aceptar: no llama.
    await u.click(within(dlg).getByRole('button', { name: 'Instalar' }))
    expect(within(dlg).getByText('Acepta los términos para instalar el paquete.')).toBeInTheDocument()
    expect(n).toBe(1)
    await u.click(within(dlg).getByRole('checkbox', { name: 'Acepto los términos' }))
    await u.click(within(dlg).getByRole('button', { name: 'Instalar' }))
    await waitFor(() => expect(calls).toHaveLength(2))
    expect(form(calls[1]!).get('accept_terms')).toBe('true')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('signature_required explica cómo seguir; otros 422 muestran el motivo del servidor', async () => {
    setup([builtin], { 'POST /api/admin/packages': { status: 422, body: { detail: 'signature_required', info: 'sin firma' } } })
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    const dlg = await open(u)
    await u.upload(within(dlg).getByLabelText(/Fichero .zip/), zip)
    await u.click(within(dlg).getByRole('button', { name: 'Instalar' }))
    const alert = await within(dlg).findByRole('alert')
    expect(alert).toHaveTextContent('El paquete no lleva firma.')
    expect(alert).toHaveTextContent('marca «Instalar sin firma»')
  })
  it('un paquete inválido lista sus problemas', async () => {
    setup([builtin], { 'POST /api/admin/packages': { status: 422, body: { detail: 'package_invalid', info: 'Los tipos no validan', problems: ['acme.Widget: icono ausente'] } } })
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    const dlg = await open(u)
    await u.upload(within(dlg).getByLabelText(/Fichero .zip/), zip)
    await u.click(within(dlg).getByRole('button', { name: 'Instalar' }))
    const alert = await within(dlg).findByRole('alert')
    expect(alert).toHaveTextContent('Los tipos no validan')
    expect(within(alert).getByText('acme.Widget: icono ausente')).toBeInTheDocument()
  })
  it('409 package_exists se explica', async () => {
    setup([builtin], { 'POST /api/admin/packages': { status: 409, body: { detail: 'package_exists', info: '' } } })
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    const dlg = await open(u)
    await u.upload(within(dlg).getByLabelText(/Fichero .zip/), zip)
    await u.click(within(dlg).getByRole('button', { name: 'Instalar' }))
    expect(await within(dlg).findByRole('alert')).toHaveTextContent('ya está instalado')
  })
})

describe('Paquetes: desinstalar', () => {
  it('confirma con el nombre y desinstala', async () => {
    const calls = setup([builtin, acme], { 'DELETE /api/admin/packages/acme': { body: { id: 'acme' } } })
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    await u.click(await screen.findByRole('button', { name: /Desinstalar acme/ }))
    const dlg = await screen.findByRole('dialog', { name: 'Desinstalar paquete' })
    expect(dlg).toHaveTextContent('«acme» 1.2.0')
    expect(dlg).toHaveTextContent('1 servidor remoto')
    expect(calls).toHaveLength(0)
    await u.click(within(dlg).getByRole('button', { name: 'Desinstalar paquete' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(await screen.findByText('Paquete «acme» desinstalado.')).toBeInTheDocument()
  })

  it('409 package_in_use dice cuántas entidades lo usan y qué hacer', async () => {
    setup([builtin, acme], { 'DELETE /api/admin/packages/acme': { status: 409, body: { detail: 'package_in_use', entities: 3 } } })
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    await u.click(await screen.findByRole('button', { name: /Desinstalar acme/ }))
    const dlg = await screen.findByRole('dialog')
    await u.click(within(dlg).getByRole('button', { name: 'Desinstalar paquete' }))
    const alert = await within(dlg).findByRole('alert')
    expect(alert).toHaveTextContent('3 entidades de algún grafo usan sus tipos')
    expect(alert).toHaveTextContent('Bórralas o cámbiales el tipo')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })
})
