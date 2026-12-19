/// <reference types="vitest/config" />
import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  build: { assetsInlineLimit: 0 },
  // worker en módulo ES: así ELK queda en su propio trozo y solo se baja si se usa (F3a-07)
  worker: { format: 'es' },
  server: {
    // `RASTRO_DEV_PROXY=https://localhost` apunta el dev server a la pila de Docker (la usan los E2E)
    proxy: { '/api': { target: process.env.RASTRO_DEV_PROXY ?? 'http://localhost:8000', changeOrigin: true, secure: false, ws: true } },
  },
  test: {
    // las pruebas de tiempo van aparte y de una en una (`npm run test:perf`): con los demás ficheros en paralelo
    // medirían la CPU compartida, no el código
    ...(process.env.RASTRO_PERF === '1'
      ? { include: ['src/**/*.perf.test.ts'], fileParallelism: false }
      : { exclude: ['e2e/**', 'node_modules/**', 'src/**/*.perf.test.ts'] }),
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    css: false,
  },
})
