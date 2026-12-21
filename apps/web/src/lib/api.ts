export interface FieldIssue {
  field: string
  message: string
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly issues: FieldIssue[]
  /** Cuerpo JSON de la respuesta de error, por si lleva más que `detail` (p. ej. el 409 de /ops). */
  readonly data: unknown

  constructor(status: number, code: string, issues: FieldIssue[] = [], data?: unknown) {
    super(code)
    this.status = status
    this.code = code
    this.issues = issues
    this.data = data
  }
}

let unauthorizedHandler: (() => void) | null = null

/** Se llama ante cualquier 401 (salvo en las llamadas marcadas con `skipUnauthorized`). */
export function setUnauthorizedHandler(fn: (() => void) | null): void {
  unauthorizedHandler = fn
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  query?: Record<string, string | number | undefined | null>
  skipUnauthorized?: boolean
  /** Cuerpo en crudo (subida de ficheros): va como `application/octet-stream`, sin JSON. */
  raw?: Blob
  /** Formulario multipart (subida de un paquete): el navegador pone el `Content-Type` con su límite. */
  form?: FormData
  /** Para abandonar una petición que ya no interesa (la validación en vivo del editor de machines). */
  signal?: AbortSignal
}

function parseIssues(detail: unknown): FieldIssue[] {
  if (!Array.isArray(detail)) return []
  return detail.flatMap((d: unknown) => {
    if (typeof d !== 'object' || d === null) return []
    const { loc, msg } = d as { loc?: unknown[]; msg?: unknown }
    const parts = Array.isArray(loc) ? loc.filter((p) => p !== 'body' && p !== 'query') : []
    const field = String(parts[parts.length - 1] ?? '')
    return [{ field, message: typeof msg === 'string' ? msg : '' }]
  })
}

/** Petición que devuelve la respuesta sin leer (descargas); los errores salen como `ApiError`, igual que en `api`. */
export async function apiRaw(path: string, opts: RequestOptions = {}): Promise<Response> {
  const method = opts.method ?? 'GET'
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (method !== 'GET') headers['X-Rastro-CSRF'] = '1'
  if (opts.raw !== undefined) headers['Content-Type'] = 'application/octet-stream'
  else if (opts.body !== undefined && opts.form === undefined) headers['Content-Type'] = 'application/json'

  const params = new URLSearchParams()
  for (const [k, v] of Object.entries(opts.query ?? {})) {
    if (v !== undefined && v !== null && v !== '') params.set(k, String(v))
  }
  const qs = params.toString()
  const url = `/api${path}${qs ? `?${qs}` : ''}`

  let res: Response
  try {
    res = await fetch(url, {
      method,
      headers,
      credentials: 'include',
      signal: opts.signal,
      body: opts.raw ?? opts.form ?? (opts.body !== undefined ? JSON.stringify(opts.body) : undefined),
    })
  } catch (e) {
    if (opts.signal?.aborted) throw e
    throw new ApiError(0, 'network')
  }
  if (res.ok) return res

  let code = 'unknown'
  let issues: FieldIssue[] = []
  let body: unknown
  try {
    const data = (await res.json()) as { detail?: unknown }
    body = data
    if (typeof data.detail === 'string') code = data.detail
    else if (res.status === 422) {
      code = 'validation'
      issues = parseIssues(data.detail)
    }
  } catch {
    /* cuerpo vacío o no JSON */
  }
  // invalid_credentials es una contraseña de re-autenticación mal escrita, no una sesión caída.
  if (res.status === 401 && !opts.skipUnauthorized && code !== 'invalid_credentials') unauthorizedHandler?.()
  throw new ApiError(res.status, code, issues, body)
}

export async function api<T = void>(path: string, opts: RequestOptions = {}): Promise<T> {
  const res = await apiRaw(path, opts)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}
