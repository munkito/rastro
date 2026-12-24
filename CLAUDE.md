<!-- CLAUDE.md publico -->
# Rastro — guía para contribuir con asistentes de código

Rastro es una plataforma self-hosted de análisis de vínculos e investigación OSINT: un grafo de entidades tipadas que se
amplía con *transforms*, guarda la procedencia de cada dato y trae integrado el cumplimiento del RGPD. Este fichero
resume lo que un asistente de código (o una persona) necesita para trabajar en el repositorio. El detalle está en
[CONTRIBUTING.md](CONTRIBUTING.md) y en `docs/`.

## Reglas

1. **Todo lo funcional va en plugins** (`plugins/<paquete>/`, con su `package.yaml`). El núcleo solo carga paquetes,
   define sus contratos y ofrece servicios comunes. Cada paquete tiene pruebas y pasa `uv run rastro-sdk verify`.
2. **Ningún fichero de código pasa de 500 líneas**, pruebas incluidas (margen hasta 550). Si va a pasar, se divide por
   responsabilidad. No cuentan los generados ni los de datos.
3. **TDD** en el núcleo: modelo de entidades, fusión, motor de transforms, machines, importación y exportación. La
   interfaz lleva tests de componentes y E2E.
4. **Nunca hay secretos en el repositorio.** Se usa `.env.example`; las claves de las fuentes se ponen con
   `scripts/credenciales.py set <fuente>` o desde la administración. Los logs nunca registran secretos ni claves.
5. Los documentos de `docs/` (`REQUIREMENTS.md`, `SYSTEM_DESIGN.md`, `ARCHITECTURE.md`, `DESIGN_SYSTEM.md`) y el
   `CHANGELOG.md` se actualizan **en el mismo commit** que el cambio que los afecta. Una decisión relevante va en un
   ADR (`docs/adr/NNNN-titulo.md`).
6. Toda pantalla nueva sigue `docs/DESIGN_SYSTEM.md`.
7. No se usan nombres, logotipos, iconos, textos ni el DSL de otras herramientas de análisis de vínculos. La
   compatibilidad de protocolo (TRX, `.mtgx`) sí, porque es interoperabilidad.
8. Commits convencionales (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`).

## Stack

| Capa | Tecnología |
|---|---|
| Frontend | React 19, TypeScript estricto, Vite, Zustand, TanStack Query, Tailwind 3.4, i18next (es por defecto, en) |
| Grafo cliente | graphology y sigma 4 (ADR 0003), con layouts en Web Worker (ForceAtlas2, elkjs) |
| API | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 async y Alembic |
| BD, cola y tiempo real | PostgreSQL 16 (JSONB, pg_trgm), Redis 7.2, arq y WebSocket |
| Auth | Argon2id, MFA TOTP, OIDC opcional y RBAC (admin, analyst, viewer, auditor) |
| Despliegue | Docker Compose (api, worker, web, postgres, redis, caddy) |
| Calidad | Ruff, mypy estricto, pytest, pytest-asyncio y respx; ESLint, Vitest, Testing Library y Playwright |

## Estructura

```
/apps/web            # interfaz
/apps/api            # API (FastAPI)
/apps/worker         # ejecución de transforms, machines, importaciones e informes
/packages/sdk-python # rastro-sdk: contrato de paquetes y verificador
/packages/schema     # JSON Schema de tipos y manifiesto + generador de tipos TS
/plugins/*           # paquetes: tipos de entidad, transforms, conjuntos de datos
/mcp                 # servidor MCP
/scripts             # credenciales.py, check_push.sh, check_full.sh y utilidades
/docs                # requisitos, diseño, arquitectura, ADR, fuentes.md, usuario/
```

## Comandos

```bash
docker compose up -d --build                      # levanta la pila (necesita .env)
uv sync --all-packages                            # entorno Python 3.12 del workspace
uv run pytest                                     # tests de la API (Postgres :55432, Redis :56379)
uv run ruff check . && uv run ruff format --check .
uv run mypy apps/api/rastro_api apps/worker/rastro_worker packages/sdk-python/rastro_sdk scripts mcp/rastro_mcp
uv run lint-imports                               # el núcleo no importa routers
uv run python scripts/check_file_size.py          # ningún fichero de código > 550 líneas
uv run rastro-sdk verify plugins/core             # verificador de contrato de un paquete
uv run python packages/schema/gen_ts.py           # regenera apps/web/src/lib/catalog.generated.ts
uv run pytest packages plugins -q                 # SDK, generador y paquetes (sin BD)
cd apps/web && npm ci && npm run lint && npm run typecheck && npm run test && npm run build
scripts/check_push.sh                             # antes de cada push: todo lo anterior en limpio + gitleaks
scripts/check_full.sh                             # además, adversariales, E2E y banco de fps
```

Base de datos y Redis de prueba:

```bash
docker run -d --rm --name rastro-testpg -e POSTGRES_USER=rastro -e POSTGRES_PASSWORD=test -e POSTGRES_DB=rastro -p 55432:5432 postgres:16-alpine
docker run -d --rm --name rastro-testredis -p 56379:6379 redis:7.2-alpine
```

Las pruebas adversariales (caja negra contra la API en marcha) se explican en `apps/api/tests_adversarial/README.md`.

## Convenciones

- Los tipos de entidad se definen en `plugins/<paquete>/entities/*.yaml`. Cambiar un YAML implica regenerar
  `catalog.generated.ts`. En `detect_priority` se prueba primero el número más alto.
- Los identificadores llevan espacio de nombres: tipos `rastro.Domain`; transforms `paquete.fuente.accion`
  (`core.dns.domain_to_ipv4`).
- La fusión de entidades es una función pura con tests exhaustivos y **solo existe en el servidor** (ADR 0002).
- El grafo solo cambia mediante operaciones (append-only) con autor, fecha y versión.
- Las expresiones de las machines se evalúan con un evaluador restringido, **nunca con `eval`**.
- Los tests de transforms usan respuestas grabadas (respx), sin llamadas reales.
- Código e identificadores en inglés. Documentación y textos de la interfaz en español, con traducción al inglés.
- Logs JSON estructurados.

