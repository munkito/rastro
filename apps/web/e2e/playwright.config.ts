import { defineConfig } from '@playwright/test'

/**
 * E2E de Rastro (F1). No forman parte de `npm run test`: se lanzan con `npm run e2e` contra una pila
 * en marcha. Variables:
 * - RASTRO_E2E_BASE_URL (por defecto https://localhost)
 * - RASTRO_E2E_USER y RASTRO_E2E_PASSWORD: credenciales de un usuario con permiso para crear casos
 *   (nunca se escriben en ficheros).
 * Chromium sale de la caché de Playwright (`~/.cache/ms-playwright`) y se lanza con GPU para que
 * WebGL (sigma) funcione igual que en un navegador de verdad.
 */
export default defineConfig({
  testDir: '.',
  testMatch: '*.spec.ts',
  outputDir: './.results',
  globalTeardown: './global-teardown.ts',
  timeout: 120_000,
  expect: { timeout: 15_000 },
  workers: 1,
  fullyParallel: false,
  reporter: [['list']],
  use: {
    baseURL: process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost',
    ignoreHTTPSErrors: true,
    locale: 'es-ES',
    viewport: { width: 1440, height: 900 },
    trace: 'retain-on-failure',
    actionTimeout: 10_000,
    launchOptions: {
      args: ['--use-angle=gl', '--enable-gpu', '--ignore-gpu-blocklist', '--enable-unsafe-swiftshader'],
    },
  },
  projects: [{ name: 'chromium', use: { channel: 'chromium' } }],
})
