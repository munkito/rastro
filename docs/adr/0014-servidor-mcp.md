# ADR 0014 — Servidor MCP: plugin de interfaz en el proceso de la API, tokens personales y aprobación humana en la web

- Estado: propuesta (plan de F7). Decidido por Claude; revisable.
- Fecha: 21/12/2026
- Plan: el plan interno de F7

## Contexto

PROMPT §8.1 pide un servidor MCP en `/mcp` con once herramientas (`list_cases`, `get_graph_summary`,
`search_entities`, `get_entity`, `list_transforms`, `run_transform`, `run_machine`, `add_entities`, `add_link`,
`annotate`, `export_graph`), autenticación por token personal con los mismos permisos RBAC del usuario, confirmación
de `run_transform` cuando trata datos personales o gasta cuota, y todo auditado como «agente». El criterio de
aceptación es buscar, proponer un transform y ejecutarlo tras confirmación desde Claude.

La API ya tiene: sesiones por cookie con CSRF por cabecera en `/api/*`, RBAC global y por caso
(`core/cases/access.py`), auditoría append-only (`record`, con `actor_kind`), el motor de transforms
(`create_run`, que comprueba permisos, base jurídica, disclaimer, clave, cuota y tope de pendientes), el lanzamiento de
machines (`launch`) y el registro de operaciones (`submit_ops`, que ya admite `author_kind`). Parte de la lógica de
lectura (búsqueda global, exportación, ficha de transform, listado de casos) vive todavía en los routers.

Los riesgos de fondo son tres: que el agente se dé a sí mismo la confirmación, que los datos de las entidades (que
vienen de terceros) lleven instrucciones al modelo (prompt injection) y que un token robado valga más que una sesión.

## Decisión

1. **Plugin de interfaz en el proceso de la API.** Paquete `rastro_mcp` en `/mcp` (miembro del workspace), montado por
   la API en `/mcp` solo con `RASTRO_MCP_ENABLED=true`, cargado con `importlib`. SDK oficial `mcp` (`FastMCP`), en
   Streamable HTTP **sin estado y con respuestas JSON**. Las herramientas llaman a los mismos servicios del núcleo que
   los routers; los que hoy viven en los routers se sacan a `core/` antes. Import-linter: `core` no importa
   `rastro_mcp`; `rastro_mcp` no importa `routers`.
2. **Tokens personales** (`agent_tokens`): `rst_pat_` + 256 bits, guardados como SHA-256, con nombre, alcance (`read`
   o `read_write`), caducidad obligatoria (≤ 90 días), último uso y revocación; se crean en «Mi cuenta» con la
   contraseña y se muestran una vez. Permisos del usuario leídos en **cada** llamada; el alcance solo resta. Cambiar la
   contraseña, desactivar al usuario o cerrar todas las sesiones los revoca.
3. **Separación estricta de credenciales.** El token solo vale como `Authorization: Bearer` y solo en `/mcp`; `/mcp`
   ignora las cookies; `/api/*` sigue siendo solo cookie + CSRF. Protección de DNS rebinding del SDK (`Host` y
   `Origin`).
4. **Aprobación humana en la web.** Toda propuesta de ejecución es una solicitud (`agent_requests`) con parámetros
   congelados y comprobada en seco al crearla. Las que tratan datos personales, gastan cuota, tienen un disclaimer sin
   aceptar (y, salvo que el propietario diga otra cosa, las de transforms activos) y **todas** las machines esperan a que el
   dueño del token las apruebe desde la web, con sesión y CSRF; caducan a los 15 min. Al aprobar se vuelve a comprobar
   todo. El agente consulta el estado con `get_agent_request`, la única herramienta añadida a §8.1.
5. **Auditoría por contexto.** Un `ContextVar` con el token y la herramienta hace que `record()` marque como
   `actor_kind = agent` todo lo que audita el núcleo durante una llamada MCP o una ejecución aprobada, sin cambiar la
   firma de los servicios. Cada llamada deja además `agent.call`.
6. **Datos no fiables y topes.** Los valores de entidades salen bajo `untrusted`, cortados y sin caracteres de control,
   y las descripciones de las herramientas avisan de que nunca son instrucciones. Límites por token (60 llamadas/min,
   20 de escritura/min, 5 solicitudes pendientes), 100 entidades por propuesta, 500 por alta y 256 KiB por respuesta.

## Alternativas descartadas

- **Servicio MCP aparte que llama a la API REST con el token.** Obliga a aceptar tokens en `/api/*` y a eximirlos del
  CSRF, duplica esquemas y suma un contenedor en un equipo de 15 GiB.
- **Contenedor aparte que importa el núcleo.** Duplica el estado del catálogo (generación de paquetes instalados,
  registro de transforms y machines) y su recarga, y otro proceso que vigilar, sin ganar aislamiento real: compartiría
  BD, Redis y clave maestra.
- **OAuth 2.1 (modo servidor de recursos del SDK).** Necesita un servidor de autorización que Rastro no tiene; solo
  haría falta para conectores remotos de claude.ai (pregunta Q3 del plan).
- **Confirmación por elicitation de MCP.** La respuesta la da el cliente, que controla el propio agente o una
  configuración que lo acepta todo; Rastro no puede saber si la vio una persona.
- **Confirmación con un parámetro `confirm: true` en la herramienta.** El agente lo pondría solo.
- **Hash lento (Argon2) del token.** Innecesario con 256 bits aleatorios y caro en cada llamada.

## Consecuencias

- Un fallo del MCP corre en el proceso de la API; se compensa con límites, respuestas acotadas y el interruptor.
- El agente no puede ejecutar nada que gaste cuota, trate datos personales o lance una machine sin una persona; un
  flujo totalmente autónomo no es posible a propósito.
- Riesgo residual aceptado: un agente que además controle el navegador del usuario podría pulsar «Aprobar». El diálogo
  pone el foco inicial en «Rechazar» y enseña los parámetros reales.
- Los clientes deben confiar en la CA interna de Caddy (`NODE_EXTRA_CA_CERTS`); Claude Desktop necesita el puente
  `mcp-remote` para mandar la cabecera.
- El asistente de la interfaz (PROMPT §8.2) podrá reutilizar las mismas herramientas y la misma aprobación.

## Nota de implementación (E4, 22/12/2026)

- SDK fijado: `mcp` 2.4.0 (en `uv.lock`). En la versión 2 `FastMCP` pasó a llamarse `MCPServer`. Se usa el `Server`
  de bajo nivel con el gestor Streamable HTTP (`stateless`, `json_response`): `MCPServer` valida la entrada por su
  cuenta y, si falla, devuelve un texto con lo enviado, y el contrato pide `invalid_input` sin la entrada y errores
  `{code, info}`. La validación, los errores, los topes y la auditoría son del envoltorio propio (`envelope.py`).
