# Servidor MCP

Servidor MCP de Rastro (F7, [ADR 0014](../docs/adr/0014-servidor-mcp.md)): plugin de interfaz que la API monta en
`/mcp` con `RASTRO_MCP_ENABLED=true`. Contrato de las herramientas: [docs/api/F7-mcp.md](../docs/api/F7-mcp.md); API
de tokens y aprobaciones: [docs/api/F7.md](../docs/api/F7.md).

Streamable HTTP **sin estado** y con respuestas JSON, en `https://<host>/mcp`. Solo se entra con un token personal
(`Authorization: Bearer rst_pat_…`); la sesión web no sirve.

## Antes de conectar

1. **Encender el MCP** en el despliegue: `RASTRO_MCP_ENABLED=true` en `.env` y `docker compose up -d api`. Con
   `false`, `/mcp` da `404` y la web no deja crear tokens.
2. **Crear un token** en «Mi cuenta» → «Acceso de agentes (MCP)»: nombre, alcance (`read` o `read_write`; un
   `viewer` o un `auditor` solo `read`), caducidad (7, 30 o 90 días) y tu contraseña. Se muestra **una sola vez**:
   guárdalo en el gestor de contraseñas o pásalo directamente al cliente.
3. **Abrir los casos al agente**: el agente solo ve los casos que tienen encendido **«Acceso del agente»** (en el
   caso, solo lo cambia su dueño o un admin). Está **apagado por defecto**, también en los casos antiguos. Un caso
   apagado no sale en `list_cases` ni en `search_entities`, y sus grafos y entidades dan `not_found`.

### El certificado de Caddy (`https://localhost`)

Con el certificado interno de Caddy, Node no confía en él hasta que se le da la raíz:

```bash
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-root.crt
export NODE_EXTRA_CA_CERTS=$PWD/caddy-root.crt   # en el entorno de Claude Code o de mcp-remote
```

`NODE_EXTRA_CA_CERTS` se lee al arrancar el proceso: ponla antes de lanzar `claude` o en el `env` de Claude Desktop.
Con un certificado público (un dominio real con Let's Encrypt) no hace falta.

## Conectar Claude Code

```bash
claude mcp add --transport http rastro https://localhost/mcp \
  --header "Authorization: Bearer <token>"
```

Comprobación: `claude mcp list` debe mostrar `rastro` conectado; pide «lista mis casos» y llamará a `list_cases`.

## Conectar Claude Desktop

Claude Desktop habla MCP por stdio: se usa el puente [`mcp-remote`](https://www.npmjs.com/package/mcp-remote) (necesita
Node). En `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "rastro": {
      "command": "npx",
      "args": ["mcp-remote", "https://localhost/mcp", "--header", "Authorization: Bearer ${RASTRO_TOKEN}"],
      "env": {
        "RASTRO_TOKEN": "<token>",
        "NODE_EXTRA_CA_CERTS": "/ruta/a/caddy-root.crt"
      }
    }
  }
}
```

El token va en `env` y no en `args` para que no aparezca en la lista de procesos. Reinicia Claude Desktop tras
editarlo.

## Qué pide aprobación

Nada que gaste, toque terceros o trate datos personales ocurre sin una persona:

| Herramienta | Qué hace | ¿Aprobación? |
|---|---|---|
| `list_cases`, `get_graph_summary`, `search_entities`, `get_entity`, `list_transforms`, `get_agent_request` | Leen | No |
| `export_graph` | Lee (rol `analyst` o `admin`) | No |
| `add_entities`, `add_link`, `annotate` | Escriben en el grafo (solo añaden; autor `agent:<usuario>`). Token `read_write` | No |
| `run_transform` | Propone un transform | Sí si trata **datos personales**, **gasta cuota**, tiene un **disclaimer** sin aceptar o es **activo**; si no, corre ya |
| `run_machine` | Propone una machine | **Siempre** |

Lo que pide aprobación queda `pending_approval` con un `approve_url` (`/agent-requests?id=…`): la persona lo revisa en
«Solicitudes del agente» (la campana avisa) y lo aprueba o lo rechaza; el agente sigue su estado con
`get_agent_request`. Caduca a los 15 minutos (`RASTRO_AGENT_REQUEST_TTL_MINUTES`). Ninguna herramienta aprueba.

Todo lo que hace el agente queda en la auditoría con `actor_kind: agent` y el token (filtro `actor_kind=agent` y
`token_id=` en `/api/audit`); aprobar o rechazar queda como acción de la persona.

## Pruebas

- Unitarias y de contrato: `uv run pytest mcp/tests` (Postgres y Redis de prueba, como la API).
  `test_contract_schemas.py` compara lo que publica `tools/list` (por un cliente MCP real) con
  `contract_table.py`, copiada a mano de `docs/api/F7-mcp.md` §4: si cambia una herramienta, cambian las dos cosas.
  `test_contract_calls.py` valida cada respuesta contra su `outputSchema` y que `invalid_input` no devuelva lo enviado.
- E2E: `apps/web/e2e/agent-mcp.spec.ts` (cliente del SDK de TypeScript contra `https://localhost/mcp`, aprobación y
  rechazo en la web, auditoría). Lo corre `scripts/check_full.sh` con `docker-compose.e2e.yml`, que enciende
  `RASTRO_MCP_ENABLED` solo en la pila E2E.

## Desarrollo

- Herramientas: una función `async (call: ToolCall, args) -> dict` con `@tool(...)` (`rastro_mcp/envelope.py`), en
  un módulo listado en `server.TOOL_MODULES`. Una herramienta nueva va también en `docs/api/F7-mcp.md` y en
  `mcp/tests/contract_table.py`.
