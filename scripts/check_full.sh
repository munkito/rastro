#!/usr/bin/env bash
# Comprobación completa, obligatoria antes de cerrar cada fase. Antes de cada push, scripts/check_push.sh
# (lo que hacía la CI de GitHub, desactivada).
#
#   1. Calidad y pruebas unitarias: ruff, mypy, import-linter, tamaño de ficheros, contratos, pytest.
#   2. Web: lint, tipos, vitest, pruebas de tiempo (de una en una) y build.
#   3. Adversariales: API + worker + DoH de pruebas en este equipo, contra la BD y Redis de prueba
#      (:55432 y :56379, ver CLAUDE.md), igual que hacía .github/workflows/full.yml.
#   4. E2E de Playwright contra la pila Docker en marcha (https://localhost), con el admin de .env.
#   5. Banco de fps (F3b-B6): 50.000 y 100.000 entidades a 30 fps o más en el peor tramo del recorrido. Necesita GPU. La primera vez crea los grafos (unos minutos).
#
# Uso: scripts/check_full.sh          (todo)
#      SKIP_E2E=1 scripts/check_full.sh   (sin E2E ni banco)
# Las credenciales de .env se leen sin imprimirse.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
step() { printf '\n== %s ==\n' "$*"; }

step "1. Calidad y pruebas unitarias"
uv sync --all-packages --frozen   # el entorno puede venir de una fase anterior (p. ej. sin el SDK de MCP)
uv run ruff check . && uv run ruff format --check .
uv run mypy apps/api/rastro_api apps/worker/rastro_worker packages/sdk-python/rastro_sdk scripts mcp/rastro_mcp
uv run lint-imports
uv run python scripts/check_file_size.py
# secretos en todo el historial (antes lo hacía la CI de GitHub)
# en un worktree se monta también el `.git` principal en su ruta (ver check_push.sh)
GIT_COMMON="$(cd "$(git rev-parse --git-common-dir)" && pwd)"
docker run --rm -v "$PWD:$PWD:ro" -v "$GIT_COMMON:$GIT_COMMON:ro" -w "$PWD" zricethezav/gitleaks:latest git "$PWD" \
  --config "$PWD/.gitleaks.toml" --redact --no-banner
uv run rastro-sdk verify plugins/core
uv run python packages/schema/gen_ts.py --check
uv run pytest -q packages plugins
# La BD de prueba de las unitarias se migra aquí: una rama con migraciones nuevas no depende de que
# alguien la haya migrado a mano.
(cd apps/api && DATABASE_URL="${TEST_DATABASE_URL:-postgresql+asyncpg://rastro:test@localhost:55432/rastro}" \
  RASTRO_MASTER_KEY=a2tra2tra2tra2tra2tra2tra2tra2tra2tra2tra2s= ../../.venv/bin/alembic upgrade head)
uv run pytest -q

step "2. Web"
(cd apps/web && npm run -s lint && npm run -s typecheck && npx vitest run && npm run -s test:perf && npm run -s build && npm run -s check:bundle)
# F8-06: dependencias de la web sin vulnerabilidades altas ni críticas conocidas (consulta el registro de npm).
# pip-audit y Semgrep, cuando estén instalados (F8-PLAN, Q5): `command -v` los salta si no.
(cd apps/web && npm audit --audit-level=high)
if command -v pip-audit >/dev/null; then reqs=$(mktemp) && uv export --frozen --no-dev --all-packages --no-hashes --no-emit-workspace > "$reqs" && pip-audit -r "$reqs" --strict; rm -f "$reqs"; fi
if command -v semgrep >/dev/null; then semgrep scan --config p/python --config p/typescript --error --quiet apps packages mcp; fi

step "3. Adversariales (API + worker + DoH local)"
for port in 8000 8053; do
  if ss -ltn | grep -q ":$port "; then echo "El puerto $port está ocupado: libéralo antes." >&2; exit 1; fi
done
PIDS=()
cleanup() { for p in "${PIDS[@]:-}"; do kill "$p" 2>/dev/null || true; done; }
trap cleanup EXIT
export DATABASE_URL=postgresql+asyncpg://rastro:test@localhost:55432/rastro
export REDIS_URL=redis://localhost:56379/2
export RASTRO_MASTER_KEY=a2tra2tra2tra2tra2tra2tra2tra2tra2tra2tra2s=   # solo para la BD de prueba
export RASTRO_BOOTSTRAP_ADMIN_USER=root RASTRO_BOOTSTRAP_ADMIN_PASSWORD=root-password-123
export RASTRO_TEST_ADMIN_USER=root RASTRO_TEST_ADMIN_PASSWORD=root-password-123
export RASTRO_PLUGINS_DIR=$ROOT/plugins RASTRO_EGRESS_ALLOW=127.0.0.1/32
export RASTRO_TEST_DOH=http://127.0.0.1:8053/dns-query
export RASTRO_MCP_ENABLED=true   # las pruebas adversariales de F7 llaman a /mcp
# miles de peticiones desde una sola IP en pocos minutos: sin el límite general de F8 (su prueba va en las
# unitarias, test_api_rate_limit y test_adv_f8_rate_about); el de inicio de sesión y los del agente siguen activos
export RASTRO_API_RATE_PER_MIN=0 RASTRO_API_RATE_PER_IP_MIN=0
docker exec rastro-testpg psql -U rastro -qc "DROP SCHEMA public CASCADE; CREATE SCHEMA public" 2>/dev/null
docker exec rastro-testredis redis-cli -n 2 FLUSHDB >/dev/null   # límites de intentos de una ejecución anterior
(cd apps/api && ../../.venv/bin/alembic upgrade head)
LOGS=$(mktemp -d)
(cd apps/api && exec ../../.venv/bin/uvicorn rastro_api.main:app --port 8000 >"$LOGS/api.log" 2>&1) & PIDS+=($!)
(cd apps/worker && exec ../../.venv/bin/arq rastro_worker.main.WorkerSettings >"$LOGS/worker.log" 2>&1) & PIDS+=($!)
.venv/bin/python -I apps/api/tests_adversarial/doh_stub.py 8053 & PIDS+=($!)
for _ in $(seq 1 30); do curl -sf localhost:8000/api/health >/dev/null && break; sleep 1; done
RASTRO_TEST_BASE_URL=http://localhost:8000 .venv/bin/pytest -q -p no:cacheprovider \
  -c apps/api/tests_adversarial/pytest.ini apps/api/tests_adversarial
cleanup; PIDS=()
for v in DATABASE_URL REDIS_URL RASTRO_MASTER_KEY RASTRO_BOOTSTRAP_ADMIN_USER RASTRO_BOOTSTRAP_ADMIN_PASSWORD \
  RASTRO_TEST_ADMIN_USER RASTRO_TEST_ADMIN_PASSWORD RASTRO_PLUGINS_DIR RASTRO_EGRESS_ALLOW RASTRO_TEST_DOH RASTRO_MCP_ENABLED \
  RASTRO_API_RATE_PER_MIN RASTRO_API_RATE_PER_IP_MIN; do unset "$v"; done

if [ "${SKIP_E2E:-}" != 1 ]; then
  step "4. E2E (pila Docker en marcha, fuentes simuladas)"
  # el worker pide las fuentes externas a scripts/e2e/sources_stub.py y la API monta /mcp
  # (RASTRO_MCP_ENABLED=true, para agent-mcp.spec.ts); al salir los dos vuelven a su configuración
  docker compose -f docker-compose.yml -f docker-compose.e2e.yml up -d --wait sources-stub worker api
  restore_worker() { docker compose up -d --wait worker api >/dev/null 2>&1 || true; docker compose -f docker-compose.yml -f docker-compose.e2e.yml rm -sf sources-stub >/dev/null 2>&1 || true; }
  trap 'cleanup; restore_worker' EXIT
  set -a; . ./.env; set +a
  (cd apps/web && RASTRO_E2E_USER="$RASTRO_BOOTSTRAP_ADMIN_USER" RASTRO_E2E_PASSWORD="$RASTRO_BOOTSTRAP_ADMIN_PASSWORD" \
    npx playwright test -c e2e/playwright.config.ts --trace off)
  restore_worker
  step "5. Banco de fps (50.000 y 100.000 entidades)"
  for n in 50000 100000; do
    (cd apps/web && RASTRO_E2E_USER="$RASTRO_BOOTSTRAP_ADMIN_USER" RASTRO_E2E_PASSWORD="$RASTRO_BOOTSTRAP_ADMIN_PASSWORD" \
      BENCH_N=$n node e2e/bench-fps.mjs)
  done
fi
step "Todo en verde"
