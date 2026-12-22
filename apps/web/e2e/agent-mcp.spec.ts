import { request as pwRequest } from '@playwright/test'
import type { APIRequestContext, Page } from '@playwright/test'
import { Client } from '@modelcontextprotocol/sdk/client/index.js'
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js'
import { caseName, credentials, expect, test } from './fixtures'
import type { Api } from './fixtures'

/**
 * F7 · E7: un agente por MCP propone, una persona aprueba en la web y el resultado llega al grafo
 * (docs/api/F7-mcp.md §4, docs/api/F7.md §2). El agente es el cliente del SDK de TypeScript
 * (`@modelcontextprotocol/sdk`, Streamable HTTP) contra `https://localhost/mcp` con un token
 * personal creado por la API, que solo vive en memoria y se revoca al acabar.
 *
 * Fuentes simuladas (`docker-compose.e2e.yml`): `core.rdap.domain` (datos personales) sobre un
 * dominio `.example` devuelve siempre el mismo registro (`scripts/e2e/stub_data/rdap.json`).
 * La pila E2E monta `/mcp` (`RASTRO_MCP_ENABLED=true` en el override de E2E).
 *
 * La CA interna de Caddy: igual que el resto de specs, el cliente MCP no comprueba el
 * certificado; aquí su `fetch` va por un contexto de Playwright con `ignoreHTTPSErrors` y sin
 * cookies (el MCP solo acepta el token).
 */
const CSRF = { 'X-Rastro-CSRF': '1' }
const BASE = process.env.RASTRO_E2E_BASE_URL ?? 'https://localhost'
const RDAP = 'core.rdap.domain'

type Out = Record<string, unknown>
interface Created {
  id: string
  token: string
}

/** `fetch` para el SDK sobre un contexto de Playwright (sin cookies, CA de Caddy aceptada). */
function fetchVia(ctx: APIRequestContext) {
  return async (url: string | URL, init?: RequestInit): Promise<Response> => {
    const headers: Record<string, string> = {}
    new Headers(init?.headers).forEach((v, k) => (headers[k] = v))
    const r = await ctx.fetch(String(url), {
      method: init?.method ?? 'GET',
      headers,
      data: typeof init?.body === 'string' ? init.body : undefined,
      failOnStatusCode: false,
      maxRedirects: 0,
    })
    const empty = [101, 204, 205, 304].includes(r.status())
    return new Response(empty ? null : await r.text(), { status: r.status(), headers: r.headers() })
  }
}

async function createToken(api: Api): Promise<Created> {
  const r = await api.req.post('/api/me/agent-tokens', {
    headers: CSRF,
    data: { name: caseName('mcp'), scope: 'read_write', expires_in_days: 7, current_password: credentials().password },
  })
  expect(r.status(), 'crear el token').toBe(201)
  const body = (await r.json()) as Created
  expect(body.token).toMatch(/^rst_pat_[A-Za-z0-9_-]{43}$/)
  return { id: body.id, token: body.token }
}

class Agent {
  private constructor(
    readonly client: Client,
    private readonly ctx: APIRequestContext,
  ) {}

  static async connect(raw: string): Promise<Agent> {
    const ctx = await pwRequest.newContext({ ignoreHTTPSErrors: true })
    const transport = new StreamableHTTPClientTransport(new URL('/mcp', BASE), {
      fetch: fetchVia(ctx),
      requestInit: { headers: { Authorization: `Bearer ${raw}` } },
    })
    const client = new Client({ name: 'rastro-e2e', version: '1.0.0' })
    await client.connect(transport)
    return new Agent(client, ctx)
  }

  /** Llama a una herramienta y devuelve su `structuredContent` (falla si es un error). */
  async call(name: string, args: Out): Promise<Out> {
    const res = await this.client.callTool({ name, arguments: args })
    expect(res.isError, `${name}: ${JSON.stringify(res.structuredContent)}`).toBeFalsy()
    return res.structuredContent as Out
  }

  async close(): Promise<void> {
    await this.client.close()
    await this.ctx.dispose()
  }
}

/** Caso con un grafo y un dominio `.example`; `agent_access` encendido o no (por defecto, apagado). */
async function seed(api: Api, agentAccess: boolean): Promise<{ caseId: string; name: string; graphId: string; domain: string; entityId: string }> {
  const c = await api.createCase(caseName('mcp'))
  const graphId = await api.createGraph(c.id, 'Grafo del agente')
  if (agentAccess) {
    const r = await api.req.patch(`/api/cases/${c.id}`, { headers: CSRF, data: { agent_access: true } })
    expect(r.ok(), 'encender el acceso del agente').toBeTruthy()
    expect(((await r.json()) as { agent_access: boolean }).agent_access).toBe(true)
  }
  const domain = `${caseName('dom')}.example`
  const r = await api.req.post(`/api/graphs/${graphId}/ops`, {
    headers: CSRF,
    data: {
      base_version: 0,
      ops: [{ op_id: crypto.randomUUID(), type: 'add_entities', payload: { entities: [{ tmp_id: 't1', type_id: 'rastro.Domain', value: domain, x: 0, y: 0 }] } }],
    },
  })
  expect(r.ok(), 'añadir el dominio').toBeTruthy()
  const entityId = (await api.state(graphId)).entities.find((e) => e.value === domain)!.id
  return { caseId: c.id, name: c.name, graphId, domain, entityId }
}

/** El agente encuentra la entidad y propone el transform de datos personales: queda pendiente. */
async function propose(agent: Agent, s: { caseId: string; graphId: string; domain: string; entityId: string }): Promise<Out> {
  const found = await agent.call('search_entities', { q: s.domain, case_id: s.caseId })
  const hits = found.hits as { entity_id: string; type_id: string; untrusted: { value: string } }[]
  expect(hits.map((h) => h.entity_id)).toEqual([s.entityId])
  expect(hits[0]!.untrusted.value).toBe(s.domain)

  const listed = await agent.call('list_transforms', { for_type: 'rastro.Domain', graph_id: s.graphId })
  const rdap = (listed.transforms as { id: string; personal_data: boolean; needs_approval: boolean; approval_reasons: string[] }[]).find((t) => t.id === RDAP)
  expect(rdap, 'el transform RDAP aparece para un dominio').toBeTruthy()
  expect(rdap!.personal_data).toBe(true)
  expect(rdap!.needs_approval).toBe(true)
  expect(rdap!.approval_reasons).toContain('personal_data')

  const out = await agent.call('run_transform', { graph_id: s.graphId, transform_id: RDAP, entity_ids: [s.entityId], reason: 'Ver el registrador' })
  expect(out.status).toBe('pending_approval')
  expect(out.run_id).toBeNull()
  expect(out.reasons).toContain('personal_data')
  expect(out.approve_url).toBe(`${BASE}/agent-requests?id=${String(out.request_id)}`)
  const status = await agent.call('get_agent_request', { request_id: out.request_id })
  expect(status.status).toBe('pending')
  return out
}

/** La persona abre el enlace que dio el agente: el diálogo se abre con el foco en «Rechazar». */
async function openRequest(page: Page, approveUrl: string): Promise<ReturnType<Page['getByRole']>> {
  await page.goto(new URL(approveUrl).pathname + new URL(approveUrl).search)
  const dialog = page.getByRole('dialog', { name: /RDAP del dominio/ })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Rechazar' })).toBeFocused()
  await expect(dialog.getByText('Ver el registrador')).toBeVisible() // el motivo del agente, como texto
  return dialog
}

async function auditOf(api: Api, caseId: string): Promise<{ action: string; actor_kind: string; details: Out }[]> {
  const r = await api.req.get('/api/audit', { params: { case_id: caseId, limit: '200' } })
  expect(r.ok(), 'leer la auditoría').toBeTruthy()
  return (await r.json()) as { action: string; actor_kind: string; details: Out }[]
}

test.describe('agente por MCP', () => {
  let token: Created | null = null
  let agent: Agent | null = null
  const cases: { id: string; name: string }[] = []

  test.beforeEach(async ({ api }) => {
    token = await createToken(api)
    agent = await Agent.connect(token.token)
  })

  test.afterEach(async ({ api }) => {
    await agent?.close()
    if (token) await api.req.delete(`/api/me/agent-tokens/${token.id}`, { headers: CSRF })
    for (const c of cases.splice(0)) await api.deleteCase(c.id, c.name)
    token = null
    agent = null
  })

  test('propone, la persona aprueba en la web y las entidades llegan al grafo, auditado como agente', async ({ page, api }) => {
    const s = await seed(api, true)
    cases.push({ id: s.caseId, name: s.name })
    const out = await propose(agent!, s)
    const rid = String(out.request_id)

    const dialog = await openRequest(page, String(out.approve_url))
    await dialog.getByRole('button', { name: 'Aprobar y ejecutar' }).click()
    await expect(page.getByText('Solicitud aprobada: se ha puesto en marcha.')).toBeVisible()

    let last: Out = {}
    await expect
      .poll(async () => ((last = await agent!.call('get_agent_request', { request_id: rid })).run as Out | undefined)?.status, { timeout: 60_000, intervals: [1_000] })
      .toBe('done')
    expect(last.status).toBe('approved')
    const run = last.run as { id: string; finished: number; failed: number; new_entities: number }
    expect(run.failed).toBe(0)
    expect(run.new_entities).toBeGreaterThan(0)

    const values = (await api.state(s.graphId)).entities.map((e) => `${e.type_id} ${e.value}`)
    expect(values).toEqual(expect.arrayContaining(['rastro.NSRecord ns1.example.net', 'rastro.NSRecord ns2.example.net']))

    const audit = await auditOf(api, s.caseId)
    const one = (action: string) => audit.find((a) => a.action === action && (a.details.request_id === rid || (a.details.agent as Out | undefined)?.request_id === rid))
    const created = one('agent.request_created')
    expect(created?.actor_kind).toBe('agent')
    expect((created?.details.agent as Out).token_id).toBe(token!.id)
    // aprobar lo hace la persona (docs/api/F7.md §2.2); la ejecución sale como agente
    expect(one('agent.request_approved')?.actor_kind).toBe('user')
    const ran = one('transform.run')
    expect(ran?.actor_kind).toBe('agent')
    expect((ran?.details.agent as Out).token_id).toBe(token!.id)
    // el filtro de la auditoría por agente y token encuentra las del agente (no la aprobación)
    const r = await api.req.get('/api/audit', { params: { actor_kind: 'agent', token_id: token!.id, limit: '200' } })
    const mine = ((await r.json()) as { action: string; actor_kind: string }[]).map((a) => a.action)
    expect(mine).toEqual(expect.arrayContaining(['agent.request_created', 'transform.run', 'search.global', 'agent.call']))
    expect(mine).not.toContain('agent.request_approved')
  })

  test('la persona rechaza: no se ejecuta nada', async ({ page, api }) => {
    const s = await seed(api, true)
    cases.push({ id: s.caseId, name: s.name })
    const out = await propose(agent!, s)
    const rid = String(out.request_id)

    await openRequest(page, String(out.approve_url))
    await page.keyboard.press('Enter') // el foco está en «Rechazar»
    await expect(page.getByText('Solicitud rechazada: no se ha ejecutado nada.')).toBeVisible()

    const status = await agent!.call('get_agent_request', { request_id: rid })
    expect(status.status).toBe('rejected')
    expect(status.run ?? null).toBeNull()
    expect((await api.state(s.graphId)).entities).toHaveLength(1)
    const audit = await auditOf(api, s.caseId)
    expect(audit.find((a) => a.action === 'agent.request_rejected' && a.details.request_id === rid)?.actor_kind).toBe('user')
    expect(audit.some((a) => a.action === 'transform.run')).toBe(false)
  })

  test('un caso con el acceso del agente apagado no existe para el agente', async ({ api }) => {
    const off = await seed(api, false)
    const on = await seed(api, true)
    cases.push({ id: off.caseId, name: off.name }, { id: on.caseId, name: on.name })

    const listed = (await agent!.call('list_cases', { status: 'all', limit: 100 })).cases as { id: string }[]
    const ids = listed.map((c) => c.id)
    expect(ids).toContain(on.caseId)
    expect(ids).not.toContain(off.caseId)
    // la búsqueda es aproximada (trigramas): puede traer el dominio parecido del otro caso, nunca este
    const hits = (await agent!.call('search_entities', { q: off.domain })).hits as { case_id: string }[]
    expect(hits.map((h) => h.case_id)).not.toContain(off.caseId)
    const res = await agent!.client.callTool({ name: 'get_graph_summary', arguments: { graph_id: off.graphId } })
    expect(res.isError).toBe(true)
    expect((res.structuredContent as Out).code).toBe('not_found')
  })
})
