import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { EntityType } from '@/lib/catalog.generated'
import { mockFetch, renderApp } from '@/test/utils'
import { TYPES } from '../graph/testTypes'
import { buildTableMapping, emptyDraft } from './mapping'
import { TableMapping } from './TableMapping'
import type { ImportPreview, ImportTemplate } from './types'

const preview = (over: Partial<ImportPreview> = {}): ImportPreview => ({
  columns: ['dominio', 'ip', 'registrador'],
  rows: [
    ['ejemplo.com', '192.0.2.1', 'Acme'],
    ['otro.org', '192.0.2.2', 'Beta'],
  ],
  sheets: [],
  sheet: null,
  total_rows: null,
  types_found: {},
  suggested: {},
  ...over,
})

function setup(templates: ImportTemplate[] = [], p = preview()) {
  const calls: { url: string; init: RequestInit }[] = []
  mockFetch((url, init) => {
    calls.push({ url, init })
    return { body: url.includes('/import-templates') ? templates : {} }
  })
  const onStart = vi.fn()
  const onSheet = vi.fn()
  renderApp(<TableMapping preview={p} types={TYPES as EntityType[]} busy={false} onSheet={onSheet} onStart={onStart} />)
  return { onStart, onSheet, calls }
}

const role = (name: string) => screen.getByRole('combobox', { name: `Qué es la columna ${name}` })

describe('asistente de mapeo de una tabla', () => {
  it('construye el mapeo: entidades con su tipo, propiedad de otra columna y un enlace', async () => {
    const u = userEvent.setup()
    const { onStart } = setup()
    await u.selectOptions(role('dominio'), 'entity')
    await u.selectOptions(screen.getByRole('combobox', { name: 'Tipo de entidad de la columna dominio' }), 'rastro.Domain')
    await u.selectOptions(role('ip'), 'entity')
    await u.selectOptions(screen.getByRole('combobox', { name: 'Tipo de entidad de la columna ip' }), 'rastro.IPv4Address')
    await u.selectOptions(role('registrador'), 'property')
    await u.selectOptions(screen.getByRole('combobox', { name: 'Propiedad de la columna (registrador)' }), '0')
    expect(screen.getByRole('textbox', { name: 'Nombre de la propiedad (registrador)' })).toHaveValue('registrador') // por defecto, el nombre de la columna
    await u.click(screen.getByRole('button', { name: 'Añadir enlace' }))
    await u.selectOptions(screen.getByRole('combobox', { name: 'Columna de origen (Enlace 1)' }), '0')
    await u.selectOptions(screen.getByRole('combobox', { name: 'Columna de destino (Enlace 1)' }), '1')
    await u.type(screen.getByRole('textbox', { name: 'Etiqueta del enlace (Enlace 1)' }), 'resuelve')
    await u.click(screen.getByRole('button', { name: 'Importar' }))
    expect(onStart).toHaveBeenCalledWith({
      header: true,
      columns: [
        { index: 0, role: 'entity', type_id: 'rastro.Domain' },
        { index: 1, role: 'entity', type_id: 'rastro.IPv4Address' },
        { index: 2, role: 'property', of: 0, name: 'registrador' },
      ],
      links: [{ source: 0, target: 1, label: 'resuelve' }],
    })
  })

  it('no envía un mapeo sin entidades y explica qué corregir', async () => {
    const u = userEvent.setup()
    const { onStart } = setup()
    await u.click(screen.getByRole('button', { name: 'Importar' }))
    expect(onStart).not.toHaveBeenCalled()
    expect(await screen.findByRole('alert')).toHaveTextContent('Marca al menos una columna como entidad.')
  })

  it('no envía una entidad sin tipo ni una propiedad sin nombre', async () => {
    const u = userEvent.setup()
    const { onStart } = setup()
    await u.selectOptions(role('dominio'), 'entity')
    await u.selectOptions(role('ip'), 'property')
    await u.clear(screen.getByRole('textbox', { name: 'Nombre de la propiedad (ip)' }))
    await u.click(screen.getByRole('button', { name: 'Importar' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('La columna dominio es una entidad: elige su tipo.')
    expect(alert).toHaveTextContent('Pon nombre a la propiedad de la columna ip.')
    expect(onStart).not.toHaveBeenCalled()
  })

  it('el selector de tipos se filtra por nombre en cualquier idioma', async () => {
    const u = userEvent.setup()
    setup()
    await u.selectOptions(role('dominio'), 'entity')
    await u.type(screen.getByRole('searchbox', { name: 'Buscar tipo para la columna dominio' }), 'ipv4')
    const list = screen.getByRole('combobox', { name: 'Tipo de entidad de la columna dominio' })
    expect(within(list).getAllByRole('option').map((o) => o.textContent)).toEqual(['Elige un tipo…', 'Dirección IPv4'])
  })

  it('sin cabecera, las columnas pasan a «Columna n» y la primera fila es de datos', async () => {
    const u = userEvent.setup()
    const { onStart } = setup()
    await u.click(screen.getByRole('checkbox', { name: 'La primera fila es la cabecera' }))
    expect(role('Columna 1')).toBeInTheDocument()
    const table = screen.getByRole('region', { name: 'Primeras filas del fichero' })
    expect(within(table).getByText('dominio')).toBeInTheDocument() // ahora es un dato
    await u.selectOptions(role('Columna 1'), 'entity')
    await u.selectOptions(screen.getByRole('combobox', { name: 'Tipo de entidad de la columna Columna 1' }), 'rastro.Domain')
    await u.click(screen.getByRole('button', { name: 'Importar' }))
    expect(onStart.mock.calls[0]![0].header).toBe(false)
  })

  it('con varias hojas deja elegir una y avisa; con una sola no hay selector', async () => {
    const u = userEvent.setup()
    const { onSheet } = setup([], preview({ sheets: ['Datos', 'Otra'], sheet: 'Datos' }))
    await u.selectOptions(screen.getByRole('combobox', { name: 'Hoja' }), 'Otra')
    expect(onSheet).toHaveBeenCalledWith('Otra')
  })

  it('la hoja elegida viaja en el mapeo', async () => {
    const u = userEvent.setup()
    const { onStart } = setup([], preview({ sheets: ['Datos', 'Otra'], sheet: 'Otra' }))
    await u.selectOptions(role('dominio'), 'entity')
    await u.selectOptions(screen.getByRole('combobox', { name: 'Tipo de entidad de la columna dominio' }), 'rastro.Domain')
    await u.click(screen.getByRole('button', { name: 'Importar' }))
    expect(onStart.mock.calls[0]![0].sheet).toBe('Otra')
  })

  it('propone sola la plantilla con exactamente las mismas columnas', async () => {
    const d = emptyDraft(3)
    d.columns[0] = { role: 'entity', typeId: 'rastro.Domain', of: null, name: '' }
    const tpl: ImportTemplate = { id: 't1', name: 'Dominios', columns: ['dominio', 'ip', 'registrador'], mapping: buildTableMapping(d), updated_at: '2026-12-01' }
    const u = userEvent.setup()
    const { onStart } = setup([tpl])
    expect(await screen.findByText('Plantilla «Dominios» aplicada: coincide con las columnas del fichero.')).toBeInTheDocument()
    expect(role('dominio')).toHaveValue('entity')
    await u.click(screen.getByRole('button', { name: 'Importar' }))
    expect(onStart).toHaveBeenCalledTimes(1)
  })

  it('no aplica una plantilla de otras columnas', async () => {
    const d = emptyDraft(3)
    d.columns[0] = { role: 'entity', typeId: 'rastro.Domain', of: null, name: '' }
    const tpl: ImportTemplate = { id: 't1', name: 'Otras', columns: ['a', 'b', 'c'], mapping: buildTableMapping(d), updated_at: '2026-12-01' }
    setup([tpl])
    await screen.findByRole('combobox', { name: 'Plantilla guardada' })
    expect(role('dominio')).toHaveValue('ignore')
  })

  it('guarda la plantilla actual con un nombre (PUT con columnas y mapeo) y rechaza guardarla incompleta', async () => {
    const u = userEvent.setup()
    const { calls } = setup()
    await u.type(screen.getByRole('textbox', { name: 'Nombre de la plantilla' }), 'Mis dominios{Enter}')
    expect(await screen.findByText('Completa el mapeo antes de guardarlo como plantilla.')).toBeInTheDocument()
    expect(calls.some((c) => c.init.method === 'PUT')).toBe(false)

    await u.selectOptions(role('dominio'), 'entity')
    await u.selectOptions(screen.getByRole('combobox', { name: 'Tipo de entidad de la columna dominio' }), 'rastro.Domain')
    await u.click(screen.getByRole('button', { name: 'Guardar plantilla' }))
    await waitFor(() => expect(calls.some((c) => c.init.method === 'PUT')).toBe(true))
    const put = calls.find((c) => c.init.method === 'PUT')!
    expect(put.url).toBe('/api/import-templates')
    expect(JSON.parse(String(put.init.body))).toMatchObject({
      name: 'Mis dominios',
      columns: ['dominio', 'ip', 'registrador'],
      mapping: { header: true, columns: [{ index: 0, role: 'entity', type_id: 'rastro.Domain' }, { index: 1, role: 'ignore' }, { index: 2, role: 'ignore' }] },
    })
  })
})
