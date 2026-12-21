# Servidor MCP

Servidor MCP de Rastro (F7, [ADR 0014](../docs/adr/0014-servidor-mcp.md)): plugin de interfaz que la API monta en
`/mcp` con `RASTRO_MCP_ENABLED=true`. Contrato de las herramientas: [docs/api/F7-mcp.md](../docs/api/F7-mcp.md).

> Borrador de E4. E7 lo completa (Claude Desktop con `mcp-remote`, la CA de Caddy y la prueba manual).

## Conectar Claude Code

1. Crea un token en «Mi cuenta» → «Acceso de agentes (MCP)» (se muestra una sola vez).
2. Con `RASTRO_MCP_ENABLED=true` en `.env` y la pila levantada:

   ```bash
   NODE_EXTRA_CA_CERTS=./root.crt claude mcp add --transport http rastro https://localhost/mcp \
     --header "Authorization: Bearer rst_pat_…"
   ```

   `root.crt` es la raíz interna de Caddy: `docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt .`

## Prueba manual (pendiente, E4/E7)

1. Pedir a Claude Code «lista mis casos»: llama a `list_cases`.
2. Pedir «busca ejemplo.com»: llama a `search_entities` y la auditoría muestra `search.global` y `agent.call` como
   «agente».

## Desarrollo

- Herramientas: una función `async (call: ToolCall, args) -> dict` con `@tool(...)` (`rastro_mcp/envelope.py`), en
  un módulo listado en `server.TOOL_MODULES`.
- Pruebas: `uv run pytest mcp/tests` (Postgres y Redis de prueba, como la API).
