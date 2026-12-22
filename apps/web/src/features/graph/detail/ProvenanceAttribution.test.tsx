import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { Provenance } from './Provenance'

describe('procedencia: atribución (F6b-1)', () => {
  it('muestra la atribución bajo la fuente y la fecha de los datos de un conjunto', () => {
    render(
      <Provenance
        items={[{ transform_id: 'registries.boe.search', source_name: 'BOE', attribution: 'Fuente de los datos: Agencia Estatal Boletín Oficial del Estado', parameters: { dataset_generation_at: '2026-12-22T09:00:00Z' }, executed_at: '2026-12-22T10:00:00Z' }]}
      />,
    )
    const attr = screen.getByText('Fuente de los datos: Agencia Estatal Boletín Oficial del Estado')
    expect(attr).toHaveClass('text-12', 'text-ink-2')
    expect(screen.getByText(/Datos a fecha de/)).toBeInTheDocument()
  })

  it('sin atribución ni conjunto no añade líneas; un valor raro no rompe', () => {
    render(<Provenance items={[{ transform_id: 'a', attribution: null, parameters: null }, { transform_id: 'b', parameters: { dataset_generation_at: undefined } }]} />)
    expect(screen.queryByText(/Datos a fecha de/)).toBeNull()
  })

  it('la licencia del registro de OSV viaja en el mismo texto', () => {
    render(<Provenance items={[{ transform_id: 'vulns.osv', attribution: 'OSV · Licencia del registro: CC-BY-4.0' }]} />)
    expect(screen.getByText(/Licencia del registro: CC-BY-4\.0/)).toBeInTheDocument()
  })
})
