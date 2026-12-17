import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { mockFetch, renderApp, user } from '@/test/utils'
import { App } from './App'

describe('App', () => {
  it('pone el título de cada pantalla y mueve el foco a <main> solo al navegar', async () => {
    mockFetch((url) => (url === '/api/auth/me' ? { body: user('analyst') } : { body: [] }))
    renderApp(<App />, '/cases')
    await screen.findByRole('heading', { name: 'Casos' })
    expect(document.title).toBe('Casos · Rastro')
    expect(screen.getByRole('main')).not.toHaveFocus()
    await userEvent.setup().click(screen.getByRole('link', { name: 'Mi cuenta' }))
    await screen.findByRole('heading', { name: 'Mi cuenta' })
    expect(document.title).toBe('Mi cuenta · Rastro')
    expect(screen.getByRole('main')).toHaveFocus()
  })
})
