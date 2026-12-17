import { request } from '@playwright/test'
import { Api } from './fixtures'

/** Al terminar, borra los casos `e2e-*` que hayan quedado (por ejemplo, de una ejecución abortada). */
export default async function globalTeardown(): Promise<void> {
  const ctx = await request.newContext({ baseURL: process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost', ignoreHTTPSErrors: true })
  try {
    const api = new Api(ctx)
    await api.login()
    await api.sweep()
  } finally {
    await ctx.dispose()
  }
}
