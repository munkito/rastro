import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp } from '@/test/utils'
import { PackagesPanel } from './PackagesPanel'

const TERMS = { status: 422, body: { detail: 'terms_not_accepted', info: 'x', terms: { disclaimer: 'Términos de A', sources: [] } } }
function setup(keys: number) {
  const bodies: FormData[] = []
  mockFetch((url, init) => {
    if ((init.method ?? 'GET') === 'GET') return { body: { packages: [], trusted_keys: keys, generation: 1 } }
    if (url === '/api/admin/packages' && init.body instanceof FormData) {
      bodies.push(init.body)
      return TERMS
    }
    return { status: 204 }
  })
  return bodies
}
const zip = (n: string) => new File(['PK'], n, { type: 'application/zip' })
const open = async (u: ReturnType<typeof userEvent.setup>) => {
  await u.click(await screen.findByRole('button', { name: /Instalar paquete/ }))
  return screen.findByRole('dialog', { name: 'Instalar paquete' })
}

describe('Instalar: términos', () => {
  it('aceptar los términos de A y cambiar a B no arrastra la aceptación', async () => {
    const bodies = setup(1)
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    const dlg = await open(u)
    const file = within(dlg).getByLabelText(/Fichero .zip/)
    await u.upload(file, zip('a.zip'))
    await u.click(within(dlg).getByRole('button', { name: 'Instalar' }))
    const accept = await within(dlg).findByRole('checkbox', { name: 'Acepto los términos' })
    await waitFor(() => expect(accept).toHaveFocus())
    await u.click(accept)
    await u.upload(file, zip('b.zip'))
    expect(within(dlg).queryByRole('checkbox', { name: 'Acepto los términos' })).toBeNull()
    await u.click(within(dlg).getByRole('button', { name: 'Instalar' }))
    await waitFor(() => expect(bodies).toHaveLength(2))
    expect(bodies[1]!.get('accept_terms')).toBe('false')
  })

  it('cambiar de modo también reinicia los términos', async () => {
    setup(1)
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    const dlg = await open(u)
    await u.upload(within(dlg).getByLabelText(/Fichero .zip/), zip('a.zip'))
    await u.click(within(dlg).getByRole('button', { name: 'Instalar' }))
    await within(dlg).findByRole('heading', { name: 'Términos del paquete' })
    await u.click(within(dlg).getByRole('radio', { name: 'Desde una URL' }))
    expect(within(dlg).queryByRole('heading', { name: 'Términos del paquete' })).toBeNull()
  })

  it('sin claves de confianza avisa, y con «sin firma» el botón lo dice', async () => {
    setup(0)
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    const dlg = await open(u)
    expect(within(dlg).getByText(/solo se puede instalar sin firma/)).toBeInTheDocument()
    await u.click(within(dlg).getByRole('checkbox', { name: 'Instalar sin firma' }))
    expect(within(dlg).getByRole('button', { name: 'Instalar sin firma' })).toBeInTheDocument()
    expect(within(dlg).getByLabelText(/Firma \(.sig\)/)).toHaveAccessibleDescription(/quién publicó el paquete/)
  })

  it('sin fichero el foco va al campo inválido y el error queda asociado', async () => {
    setup(1)
    const u = userEvent.setup()
    renderApp(<PackagesPanel />)
    const dlg = await open(u)
    await u.click(within(dlg).getByRole('button', { name: 'Instalar' }))
    const file = within(dlg).getByLabelText(/Fichero .zip/)
    expect(file).toHaveFocus()
    expect(file).toHaveAccessibleDescription('Elige el fichero .zip del paquete.')
  })
})
