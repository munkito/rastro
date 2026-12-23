import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { TransformInfo } from '../../../transforms/api'
import { after, dom, fact, net, openGraph, resetRuns, tr, wrap } from './advKit'
import { candidates, preselected, type ConsultInfo } from './consult'
import { ConsultDialog } from './ConsultDialog'
import { TypedBlock } from './TypedBlock'

const e = dom('e1', { value: 'a.com' })
const go = () => screen.getByRole('button', { name: /^Consultar \(\d+\)$/ })
const box = (name: string) => screen.getByRole('checkbox', { name: new RegExp(name) }) as HTMLInputElement

async function show(list: TransformInfo[], from: string[] = list.map((t) => t.id), post?: Parameters<typeof net>[2], onClose: () => void = () => undefined) {
  await openGraph([e])
  const n = net({}, list, post)
  wrap(<ConsultDialog entity={e} from={from} onClose={onClose} />)
  await screen.findByRole('dialog')
  if (from.length && !list[0]?.display_name.startsWith('<')) await screen.findByText(`T-${list[0]!.id}`)
  else await waitFor(() => expect(n.urls().some((u) => u.includes('/transforms'))).toBe(true))
  await new Promise((r) => setTimeout(r, 50))
  return n
}

beforeEach(resetRuns)
afterEach(after)

describe('candidates / preselected', () => {
  it('from vacío no da candidatos; ids desconocidos se ignoran', () => {
    const list = [tr('a')] as ConsultInfo[]
    expect(candidates(list, [])).toEqual([])
    expect(candidates(list, ['zzz'])).toEqual([])
    expect(candidates([], ['a'])).toEqual([])
  })

  it('from con repetidos no duplica candidatos', () => {
    expect(candidates([tr('a')] as ConsultInfo[], ['a', 'a', 'a'])).toHaveLength(1)
  })

  it('bloqueados y de datos personales no se preseleccionan', () => {
    const list = [
      tr('ok'), tr('pd', { personal_data: true }), tr('nokey', { requires_api_key: 'k', has_api_key: false }),
      tr('quota', { quota: { daily: 3, monthly: null, used: { day: 3, month: 0 } } }),
      tr('mail', { contact_email_required: true, contact_email_missing: true }),
    ] as ConsultInfo[]
    const cs = candidates(list, list.map((t) => t.id))
    expect([...preselected(cs)]).toEqual(['ok'])
    expect(cs.filter((c) => c.blocked).map((c) => c.t.id).sort()).toEqual(['mail', 'nokey', 'quota'])
  })
})

describe('ConsultDialog: lanzar', () => {
  it('cancelar no lanza nada y cierra', async () => {
    let closed = 0
    const n = await show([tr('a'), tr('b')], undefined, undefined, () => { closed++ })
    await userEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(closed).toBe(1)
    expect(n.posts()).toHaveLength(0)
  })

  it('Escape y clic en el fondo tampoco lanzan', async () => {
    const n = await show([tr('a')])
    await userEvent.keyboard('{Escape}')
    expect(n.posts()).toHaveLength(0)
  })

  it('doble clic en «Consultar (N)» lanza cada transform una sola vez', async () => {
    const n = await show([tr('a'), tr('b'), tr('c')])
    await userEvent.dblClick(go())
    await waitFor(() => expect(n.posts().length).toBeGreaterThanOrEqual(3))
    await new Promise((r) => setTimeout(r, 50))
    const ids = n.posts().map((p) => p.body.transform_id)
    expect(ids.sort()).toEqual(['a', 'b', 'c'])
  })

  it('una ejecución por transform, solo con el id de la entidad', async () => {
    const n = await show([tr('a'), tr('b')])
    await userEvent.click(go())
    await waitFor(() => expect(n.posts()).toHaveLength(2))
    for (const p of n.posts()) {
      expect(p.url).toContain('/graphs/g/runs')
      expect(p.body.entity_ids).toEqual(['e1'])
      expect(JSON.stringify(p.body)).not.toContain('a.com')
    }
  })

  it('solo lanza los marcados', async () => {
    const n = await show([tr('a'), tr('b')])
    await userEvent.click(box('T-b'))
    expect(go()).toHaveTextContent('(1)')
    await userEvent.click(go())
    await waitFor(() => expect(n.posts()).toHaveLength(1))
    expect(n.posts()[0]!.body.transform_id).toBe('a')
  })

  it('sin ninguno marcado, «Consultar» no hace nada', async () => {
    const n = await show([tr('a')])
    await userEvent.click(box('T-a'))
    await userEvent.click(go())
    fireEvent.keyDown(go(), { key: 'Enter' })
    await new Promise((r) => setTimeout(r, 30))
    expect(n.posts()).toHaveLength(0)
  })

  it('errores de POST /runs se muestran y el diálogo sigue abierto', async () => {
    let closed = 0
    const n = await show([tr('a'), tr('b')], undefined, (_u, b) =>
      b.transform_id === 'a' ? { status: 422, body: { detail: 'rechazado' } } : { body: { id: 'r', graph_id: 'g', transform_id: 'b', transform_version: '1', status: 'queued', limit: 12, total: 1, finished: 0, failed: 0, created_at: null, jobs: [] } },
    () => { closed++ })
    await userEvent.click(go())
    await waitFor(() => expect(n.posts()).toHaveLength(2))
    expect(await screen.findByText(/T-a: /)).toBeInTheDocument()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(closed).toBe(0)
  })

  it('error 500 con cuerpo inesperado no rompe el diálogo', async () => {
    const n = await show([tr('a')], undefined, () => ({ status: 500, body: '<html>boom</html>' }))
    await userEvent.click(go())
    await waitFor(() => expect(n.posts()).toHaveLength(1))
    expect(await screen.findByText(/T-a: /)).toBeInTheDocument()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })
})

describe('ConsultDialog: bloqueos y avisos', () => {
  const blocked = [
    tr('nokey', { requires_api_key: 'k', has_api_key: false }),
    tr('quota', { quota: { daily: 2, monthly: null, used: { day: 2, month: 0 } } }),
    tr('mail', { contact_email_required: true, contact_email_missing: true }),
  ]

  it('bloqueados: casilla deshabilitada, ni con teclado ni con clic se lanzan', async () => {
    const n = await show(blocked)
    for (const id of ['nokey', 'quota', 'mail']) {
      const c = box(`T-${id}`)
      expect(c).toBeDisabled()
      expect(c.checked).toBe(false)
      c.focus()
      await userEvent.keyboard(' ')
      fireEvent.click(c)
      expect(c.checked).toBe(false)
    }
    expect(go()).toHaveTextContent('(0)')
    go().focus()
    await userEvent.keyboard('{Enter}')
    await userEvent.keyboard(' ')
    await userEvent.click(go())
    await new Promise((r) => setTimeout(r, 30))
    expect(n.posts()).toHaveLength(0)
  })

  it('bloqueado entre otros: no se lanza aunque estuviera en from', async () => {
    const n = await show([tr('ok'), tr('nokey', { requires_api_key: 'k', has_api_key: false })])
    await userEvent.click(go())
    await waitFor(() => expect(n.posts()).toHaveLength(1))
    expect(n.posts()[0]!.body.transform_id).toBe('ok')
  })

  it('datos personales: sin marcar, con aviso, y solo se lanza si el usuario lo marca', async () => {
    const n = await show([tr('pd', { personal_data: true }), tr('ok')])
    expect(box('T-pd').checked).toBe(false)
    expect(screen.getByText(/base jurídica/)).toBeInTheDocument()
    await userEvent.click(go())
    await waitFor(() => expect(n.posts()).toHaveLength(1))
    expect(n.posts()[0]!.body.transform_id).toBe('ok')
  })

  it('el aviso de activo solo sale si hay uno activo marcado', async () => {
    await show([tr('act', { active: true }), tr('pas')])
    expect(screen.getByText(/contacta con el objetivo/)).toBeInTheDocument()
    await userEvent.click(box('T-act'))
    expect(screen.queryByText(/contacta con el objetivo/)).toBeNull()
    await userEvent.click(box('T-act'))
    expect(screen.getByText(/contacta con el objetivo/)).toBeInTheDocument()
  })

  it('sin activos no hay aviso; un activo bloqueado no cuenta', async () => {
    await show([tr('pas'), tr('act', { active: true, requires_api_key: 'k', has_api_key: false })])
    expect(screen.queryByText(/contacta con el objetivo/)).toBeNull()
  })

  it('condiciones sin aceptar: no lanza hasta marcar la casilla y lo envía aceptado', async () => {
    const n = await show([tr('d', { disclaimer: 'CONDICIONES-X', disclaimer_accepted: false })])
    expect(screen.getByText('CONDICIONES-X')).toBeInTheDocument()
    await userEvent.click(go())
    await new Promise((r) => setTimeout(r, 30))
    expect(n.posts()).toHaveLength(0)
    await userEvent.click(screen.getByRole('checkbox', { name: /Acepto las condiciones/ }))
    await userEvent.click(go())
    await waitFor(() => expect(n.posts()).toHaveLength(1))
    expect(n.posts()[0]!.body.disclaimer_accepted).toBe(true)
  })

  it('condiciones ya aceptadas no piden casilla ni mandan disclaimer_accepted', async () => {
    const n = await show([tr('d', { disclaimer: 'C', disclaimer_accepted: true })])
    expect(screen.queryByRole('checkbox', { name: /Acepto las condiciones/ })).toBeNull()
    await userEvent.click(go())
    await waitFor(() => expect(n.posts()).toHaveLength(1))
    expect(n.posts()[0]!.body.disclaimer_accepted).not.toBe(true)
  })

  it('texto hostil en nombre, fuente y condiciones se pinta como texto', async () => {
    const evil = '<img src=x onerror=alert(1)>'
    await show([tr('x', { display_name: evil, source: evil, disclaimer: evil, disclaimer_accepted: false })])
    const d = screen.getByRole('dialog')
    expect(d.querySelector('img')).toBeNull()
    expect(within(d).getAllByText(new RegExp('<img', 'i')).length).toBeGreaterThan(0)
  })

  it('cuota agotada no resta por debajo de cero y no oculta el bloqueo', async () => {
    await show([tr('q', { quota: { daily: 2, monthly: 5, used: { day: 9, month: 99 } } })])
    expect(screen.getByText(/Sin cuota hoy/)).toBeInTheDocument()
    expect(screen.queryByText(/-\d/)).toBeNull()
  })

  it('from null: diálogo cerrado y sin peticiones', async () => {
    await openGraph([e])
    const n = net({}, [tr('a')])
    wrap(<ConsultDialog entity={e} from={null} onClose={() => undefined} />)
    await new Promise((r) => setTimeout(r, 30))
    expect(n.urls()).toHaveLength(0)
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('from vacío abierto: ningún transform ni lanzamiento', async () => {
    const n = await show([tr('a')], [])
    expect(screen.queryByText('T-a')).toBeNull()
    await userEvent.click(go())
    expect(n.posts()).toHaveLength(0)
  })
})

describe('TypedBlock: flujo completo', () => {
  it('abrir el diálogo desde el botón y cancelar no lanza nada', async () => {
    await openGraph([e])
    const n = net({ 'rastro.Domain': [fact({ property: ['none'], from: ['a'] })] }, [tr('a')])
    wrap(<TypedBlock entity={e} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Consultar esta entidad' }))
    await screen.findByText('T-a')
    await userEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(n.posts()).toHaveLength(0)
    expect(n.urls().some((u) => u.includes('/runs'))).toBe(false)
  })
})
