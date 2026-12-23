#!/usr/bin/env bash
# Comprobación antes de cada push: lo mismo que hacía la CI de GitHub (`.github/workflows/ci.yml`),
# desactivada. Mismos comandos, desde
# las mismas carpetas y con el mismo entorno: sin `.env` ni variables locales (solo PATH y HOME, más
# las dos de la CI), para que no pase aquí lo que fallaría allí.
#
#   1. Repositorio: tamaño de ficheros, secretos (gitleaks sobre lo que se va a subir) y
#      `docker compose config`.
#   2. Python: lint, tipos, contratos, verificador de paquetes, tipos TS del catálogo, tests sin BD,
#      migraciones (subir, bajar, subir y comprobar) y la suite completa en una sola sesión de pytest.
#   3. Web: lint, tipos, vitest, pruebas de tiempo y build.
#
# Necesita la BD y el Redis de prueba en marcha (:55432 y :56379, ver CLAUDE.md) y Docker (gitleaks).
# Uso: scripts/check_push.sh            (contra origin/main)
#      BASE=<ref> scripts/check_push.sh (secretos desde otra referencia)
# Variables opcionales: TEST_DATABASE_URL y TEST_REDIS_URL (por defecto, las de la CI).
set -euo pipefail
cd "$(dirname "$0")/.."
step() { printf '\n== %s ==\n' "$*"; }

DB_URL="${TEST_DATABASE_URL:-postgresql+asyncpg://rastro:test@localhost:55432/rastro}"
REDIS="${TEST_REDIS_URL:-redis://localhost:56379/1}"
BASE="${BASE:-origin/main}"
# el entorno de la CI: nada heredado salvo lo imprescindible
ci() { env -i PATH="$PATH" HOME="$HOME" TEST_DATABASE_URL="$DB_URL" TEST_REDIS_URL="$REDIS" "$@"; }

step "1. Repositorio"
ci python3 scripts/check_file_size.py
# en un worktree, `.git` es un fichero que apunta al repositorio principal: se monta también ese `.git`, en su ruta,
# o gitleaks no encuentra el historial y no revisa nada (pasaba hasta F6c)
GIT_COMMON="$(cd "$(git rev-parse --git-common-dir)" && pwd)"
docker run --rm -v "$PWD:$PWD:ro" -v "$GIT_COMMON:$GIT_COMMON:ro" -w "$PWD" zricethezav/gitleaks:latest git "$PWD" \
  --config "$PWD/.gitleaks.toml" --redact --no-banner --log-opts="$BASE..HEAD"
ci env POSTGRES_PASSWORD=x RASTRO_MASTER_KEY=x REDIS_PASSWORD=x docker compose config -q

step "2. Python"
ci uv sync --all-packages --frozen
ci uv run ruff check . && ci uv run ruff format --check .
ci uv run mypy apps/api/rastro_api apps/worker/rastro_worker packages/sdk-python/rastro_sdk scripts mcp/rastro_mcp
ci uv run lint-imports
ci uv run rastro-sdk verify plugins/core
# F6b-1 a F6b-3: los paquetes de fuentes (encuentran core en la carpeta hermana)
for p in infra vulns registries sanctions crypto geo breaches threatintel exposure exposure_cn webtech people contacts; do ci uv run rastro-sdk verify "plugins/$p"; done
ci uv run python packages/schema/gen_ts.py --check
ci uv run pytest -q packages plugins
(cd apps/api && ci env DATABASE_URL="$DB_URL" sh -c \
  'uv run alembic upgrade head && uv run alembic downgrade base && uv run alembic upgrade head && uv run alembic check')
ci uv run pytest -q

step "3. Web"
(cd apps/web && ci npm ci && ci npm run lint && ci npm run typecheck && ci npm run test \
  && ci npm run test:perf && ci npm run build)

printf '\nTodo en verde: se puede subir.\n'
