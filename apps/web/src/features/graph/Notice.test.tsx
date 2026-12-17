import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { NoticeToast } from './Notice'
import { useGraphStore } from './store'

const flash = (n: Parameters<ReturnType<typeof useGraphStore.getState>['flash']>[0]) => act(() => useGraphStore.getState().flash(n))

describe('aviso de pegado', () => {
  afterEach(() => act(() => useGraphStore.getState().dismissNotice()))

  it('distingue entidades nuevas, fundidas, descartadas y repetidas, con plural', () => {
    render(<NoticeToast />)
    flash({ code: 'pasted', created: 1, merged: 1, ignored: 2, duplicates: 1 })
    expect(screen.getByText('Pegado: 1 entidad nueva. 1 se fundió con una entidad existente. 2 descartadas, 1 repetida.')).toBeInTheDocument()
    flash({ code: 'pasted', created: 1200, merged: 3, ignored: 0, duplicates: 0 })
    expect(screen.getByText(/Pegado: 1\.?200 entidades nuevas\. 3 se fundieron con entidades existentes\.$/)).toBeInTheDocument()
  })

  it('si solo se funden, dice cuántas; si no hay nada, avisa', () => {
    render(<NoticeToast />)
    flash({ code: 'pasted', created: 0, merged: 1, ignored: 0, duplicates: 0 })
    expect(screen.getByText('Pegado: 0 entidades nuevas. 1 se fundió con una entidad existente.')).toBeInTheDocument()
    flash({ code: 'pasted', created: 0, merged: 0, ignored: 3, duplicates: 0 })
    expect(screen.getByText('No se encontró nada que pegar.')).toBeInTheDocument()
  })
})
