"""Aplicación FastAPI de Rastro."""

import importlib
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager, nullcontext
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis.asyncio import Redis
from sqlalchemy import text

from rastro_api.bootstrap import ensure_bootstrap_admin
from rastro_api.core.catalog import load_catalog_service
from rastro_api.core.datasets.registry import load_dataset_registry
from rastro_api.core.formats.registry import load_format_registry
from rastro_api.core.machines.registry import MachineRegistry
from rastro_api.core.packages.runtime import CatalogRuntime, refresh_state
from rastro_api.core.reports.registry import load_report_registry
from rastro_api.core.secrets.crypto import load_master_key
from rastro_api.core.transforms import queue
from rastro_api.core.transforms.registry import load_registry
from rastro_api.db.base import get_engine, init_engine
from rastro_api.logging_setup import configure_logging, log
from rastro_api.middleware import JsonDepthLimit, make_middleware
from rastro_api.ratelimit import WebSocketRateLimit, rate_limit
from rastro_api.routers import (
    admin_datasets,
    admin_key_check,
    admin_machines,
    admin_packages,
    admin_remote,
    admin_remote_trx,
    admin_retention,
    admin_transforms,
    admin_webhooks,
    agent_requests,
    agent_tokens,
    audit,
    auth,
    cases,
    catalog,
    graph_ops,
    graphs,
    import_templates,
    imports,
    machine_runs,
    machine_schedules,
    machine_triggers,
    machines,
    notifications,
    prefs,
    reports,
    runs,
    search,
    users,
    ws,
    ws_machines,
)
from rastro_api.settings import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    load_master_key(settings.master_key.get_secret_value())  # falla pronto si es inválida
    app.state.catalog = load_catalog_service(settings.plugins_dir)  # falla pronto si no valida
    app.state.transforms = load_registry(app.state.catalog, settings.plugins_dir)
    app.state.formats = load_format_registry(settings.plugins_dir)
    app.state.reports = load_report_registry(settings.plugins_dir)
    # conjuntos de datos (F6b-1, ADR 0015): solo los de los paquetes de `plugins/`
    app.state.datasets = load_dataset_registry(
        settings.plugins_dir, max_bytes_ceiling=settings.dataset_max_bytes
    )
    if settings.contact_email_invalid:  # F6b-1 D4: se ignora y las fuentes que lo piden fallan
        log.warning("settings.contact_email_invalid", note="RASTRO_CONTACT_EMAIL no es un correo")
    init_engine(settings.database_url)
    # paquetes instalados (F6 · E5): se cargan de la BD y se recargan si cambia la generación
    app.state.catalog_rt = rt = CatalogRuntime(
        app.state.catalog,
        app.state.transforms,
        plugins_dir=settings.plugins_dir,
        check_seconds=settings.catalog_check_seconds,
    )
    await rt.refresh(force=True)
    app.state.catalog, app.state.transforms = rt.catalog, rt.registry
    # machines (F5): de disco al arrancar; las de paquetes instalados, con la generación
    app.state.machines = MachineRegistry(plugins_dir=settings.plugins_dir, runtime=rt)
    app.state.redis = Redis.from_url(settings.redis_url)
    app.state.arq = await queue.open_pool(settings.redis_url)
    await ensure_bootstrap_admin()
    log.info("api.started")
    # servidor MCP (F7): su gestor de sesiones vive dentro del de la API
    async with app.state.mcp_lifespan or nullcontext():
        yield
    await app.state.arq.aclose()
    await app.state.redis.aclose()
    await get_engine().dispose()


async def catalog_refresh(request: Request, call_next: Any) -> Response:
    """Antes de cada petición a la API, el catálogo de la generación actual (F6 · E5): como mucho
    una consulta cada `RASTRO_CATALOG_CHECK_SECONDS`."""
    if request.url.path.startswith("/api/") and request.url.path != "/api/health":
        await refresh_state(request.app.state)
    response: Response = await call_next(request)
    return response


def mount_mcp(app: FastAPI) -> AbstractAsyncContextManager[None] | None:
    """Con `RASTRO_MCP_ENABLED`, monta el plugin de interfaz `rastro_mcp` en `/mcp` (ADR 0014) y
    devuelve su contexto de vida. Se carga con `importlib`: `rastro_api` no depende de él."""
    if not get_settings().mcp_enabled:
        return None
    plugin = importlib.import_module("rastro_mcp")
    ctx: AbstractAsyncContextManager[None] = plugin.mount(app)
    return ctx


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Rastro API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    # El último añadido queda por fuera: `JsonDepthLimit` va por dentro del middleware HTTP, para
    # que su error salga en la ruta (al leer el cuerpo) y lo convierta en 422 el manejador de
    # `HTTPException`, no dentro del grupo de tareas de `BaseHTTPMiddleware`.
    app.add_middleware(JsonDepthLimit)
    app.add_middleware(WebSocketRateLimit)
    app.middleware("http")(catalog_refresh)
    app.middleware("http")(rate_limit)
    app.middleware("http")(make_middleware(settings.max_body_bytes))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Sin "input" ni "ctx": un 422 nunca devuelve lo enviado (p. ej. una contraseña).
        errors = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return JSONResponse({"detail": errors}, status_code=422)

    for module in (
        auth,
        users,
        cases,
        graphs,
        graph_ops,
        prefs,
        search,
        audit,
        catalog,
        runs,
        admin_transforms,
        admin_remote,
        admin_remote_trx,
        admin_packages,
        ws,
        imports,
        import_templates,
        reports,
        # F5 (E3 los monta todos; E4, E5 y E6 solo añaden rutas a los suyos)
        machines,
        machine_runs,
        ws_machines,
        machine_triggers,
        machine_schedules,
        notifications,
        admin_machines,
        admin_webhooks,
        # F7 (E1 los monta vacíos; E3 añade las rutas)
        agent_tokens,
        agent_requests,
        # F6b-1 (E1a lo monta con las rutas en 501; E1b pone la lógica)
        admin_datasets,
        # F6b-2: asistente de credenciales
        admin_key_check,
        # F8 · E2: retención y purga
        admin_retention,
    ):
        app.include_router(module.router)
    app.state.mcp_lifespan = mount_mcp(app)

    @app.get("/api/about")
    async def about() -> dict[str, str]:
        """Nombre, versión, licencia y código fuente (AGPL-3.0, §13; F8-09). Sin sesión."""
        return {
            "name": "Rastro",
            "version": app.version,
            "license": "AGPL-3.0-only",
            "source_url": get_settings().source_url,
        }

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        status = {"status": "ok", "db": "ok", "redis": "ok"}
        try:
            async with get_engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            status["db"] = status["status"] = "error"
        try:
            await app.state.redis.ping()
        except Exception:
            status["redis"] = status["status"] = "error"
        return status

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
