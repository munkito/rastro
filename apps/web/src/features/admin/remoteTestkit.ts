import type { RemoteServer } from './remoteApi'

export const SECRET = 'tok-SECRETO-0123456789abcdef'

export const server = (over: Partial<RemoteServer> = {}): RemoteServer => ({
  id: 's1',
  name: 'ejemplo',
  kind: 'rastro',
  url: 'https://remoto.example',
  enabled: true,
  has_token: true,
  manifest: { protocol: 'rastro-remote/1', transforms: [{ id: 'dominio_a_saludo', display_name: 'Dominio a saludo' }] },
  transforms: ['dominio_a_saludo'],
  manifest_read_at: '2026-12-20T12:00:00+00:00',
  manifest_error: null,
  created_at: '2026-12-19T12:00:00+00:00',
  package: null,
  ...over,
})

export interface Call {
  url: string
  method: string
  body: unknown
}

export const parse = (init: RequestInit): unknown => (typeof init.body === 'string' ? JSON.parse(init.body) : init.body)
