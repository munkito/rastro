# Rastro

Plataforma self-hosted de análisis de vínculos e investigación OSINT: un grafo de entidades tipadas que se amplía con consultas a fuentes de datos, guarda la procedencia de cada dato e integra el cumplimiento del RGPD.

Estado: **F0 terminada** (base: usuarios, roles, casos, grafos vacíos y auditoría). El plan está en el plan interno.

## Arrancar

Requisitos: Docker con Compose v2.

```bash
cp .env.example .env    # rellena POSTGRES_PASSWORD, REDIS_PASSWORD, RASTRO_MASTER_KEY y RASTRO_BOOTSTRAP_ADMIN_PASSWORD
docker compose up -d --build
```

Abre https://localhost (el certificado es interno: acepta el aviso del navegador) y entra con el admin de `.env`.
Si el puerto 80 o el 443 están ocupados, cambia `RASTRO_HTTP_PORT` y `RASTRO_HTTPS_PORT` en `.env`.

## Desarrollo

```bash
uv sync --all-packages                  # Python 3.12
uv run pytest                           # necesita Postgres en :55432 y Redis en :56379 (ver CI)
uv run ruff check . && uv run mypy apps/api/rastro_api
cd apps/web && npm ci && npm run dev    # frontend con proxy a la API en :8000
```

Documentación: [requisitos](docs/REQUIREMENTS.md), [diseño](docs/SYSTEM_DESIGN.md), [arquitectura](docs/ARCHITECTURE.md), [sistema de diseño](docs/DESIGN_SYSTEM.md), [API F0](docs/api/F0.md) y [changelog](docs/CHANGELOG.md).
