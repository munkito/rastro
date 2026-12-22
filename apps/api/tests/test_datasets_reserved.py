"""Piezas reservadas de F6b-1 · E1a (F6b-1-PLAN §2.4): variables nuevas, tablas de la migración
0018, router de administración montado, cron y job del worker, y rechazo de `datasets` en un
paquete instalable."""

from typing import Any

import httpx
import pytest
from sqlalchemy import text

from rastro_api import main
from rastro_api.db.base import get_engine
from rastro_api.settings import Settings, get_settings
from tests.conftest import Client, MakeClient
from tests.package_fixtures import upload, zip_of

DATASET = {
    "id": "lista",
    "display_name": "Lista",
    "source": "fuente",
    "mode": "snapshot",
    "urls": ["https://lista.example/l.csv"],
    "hosts": ["lista.example"],
    "refresh": "1h",
    "max_bytes": 1024,
    "max_records": 10,
    "parser": "datasets/lista.py:parse",
}
SOURCE = {
    "id": "fuente",
    "auth": "none",
    "docs_url": "https://lista.example",
    "license": "CC0",
    "test_call": "acme.fuente.x",
}


def _settings(**env: str) -> Settings:
    base = {"DATABASE_URL": "postgresql+asyncpg://x", "REDIS_URL": "redis://x", **env}
    return Settings(RASTRO_MASTER_KEY="x" * 44, **base)  # type: ignore[call-arg]


def test_settings_defaults() -> None:
    s = get_settings()
    assert s.dataset_max_bytes == 64 * 1024 * 1024
    assert s.dataset_parse_mem_mb == 512
    assert s.datasets_enabled is True


@pytest.mark.parametrize(
    ("raw", "email", "invalid"),
    [
        ("", None, False),
        ("  ", None, False),
        ("osint@ejemplo.es", "osint@ejemplo.es", False),
        (" osint@ejemplo.es ", "osint@ejemplo.es", False),
        ("no-es-correo", None, True),
        ("a@b", None, True),
        ("a b@ejemplo.es", None, True),
        ("a@ejemplo.es; (x)", None, True),
        ("a@ejemplo.es\r\nX-Inyectada: 1", None, True),
    ],
)
def test_contact_email(raw: str, email: str | None, invalid: bool) -> None:
    s = _settings(RASTRO_CONTACT_EMAIL=raw)
    assert s.contact_email == email
    assert s.contact_email_invalid is invalid


@pytest.mark.parametrize(
    ("env", "value"),
    [("off", False), ("on", True), ("false", False)],
)
def test_datasets_switch(env: str, value: bool) -> None:
    assert _settings(RASTRO_DATASETS=env).datasets_enabled is value


@pytest.mark.parametrize(
    "env",
    [
        {"RASTRO_DATASET_MAX_BYTES": str(512 * 1024 * 1024)},
        {"RASTRO_DATASET_MAX_BYTES": "10"},
        {"RASTRO_DATASET_PARSE_MEM_MB": "64"},
    ],
)
def test_dataset_limits_out_of_range(env: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        _settings(**env)


async def test_migration_0018_tables(started_app: None) -> None:
    async with get_engine().connect() as conn:
        tables = set(
            (
                await conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                )
            ).scalars()
        )
        cols = set(
            (
                await conn.execute(
                    text(
                        "SELECT table_name || '.' || column_name FROM information_schema.columns"
                        " WHERE table_name IN ('provenance', 'transform_jobs')"
                    )
                )
            ).scalars()
        )
    assert {"datasets", "dataset_records", "dataset_names", "dataset_partitions"} <= tables
    expected = {"provenance.attribution", "transform_jobs.error_code", "transform_jobs.retry_after"}
    assert expected <= cols


def test_admin_datasets_router_is_mounted() -> None:
    from rastro_api.routers import admin_datasets

    assert main.admin_datasets is admin_datasets
    paths = {getattr(r, "path", "") for r in admin_datasets.router.routes}
    assert {"/api/admin/datasets", "/api/admin/datasets/{dataset_id}"} <= paths


async def test_admin_datasets_stub_answers_501_only_to_admin(
    admin: Client, make_user: MakeClient, anon: httpx.AsyncClient
) -> None:
    assert (await admin.get("/api/admin/datasets")).status_code == 501
    assert (await admin.get("/api/admin/datasets/infra.tor_exits")).status_code == 501
    assert (await admin.post("/api/admin/datasets/infra.tor_exits/refresh")).status_code == 501
    assert (await admin.get("/api/admin/datasets/Infra.x")).status_code == 422
    analyst = await make_user("ana", role="analyst")
    assert (await analyst.get("/api/admin/datasets")).status_code == 403
    assert (await anon.get("/api/admin/datasets")).status_code == 401
    no_csrf = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=main.app),
        base_url="https://test",
        cookies=admin.cookies,
    )
    async with no_csrf:
        r = await no_csrf.post("/api/admin/datasets/infra.tor_exits/clear")
    assert r.status_code == 403


def test_worker_registers_job_and_cron() -> None:
    from rastro_worker import datasets_tick
    from rastro_worker.datasets_job import refresh_dataset
    from rastro_worker.main import WorkerSettings

    funcs = [getattr(f, "coroutine", f) for f in WorkerSettings.functions]
    assert refresh_dataset in funcs
    crons = [c.coroutine for c in WorkerSettings.cron_jobs]
    assert datasets_tick.datasets_tick in crons


async def test_datasets_tick_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    from rastro_worker import datasets_tick
    from rastro_worker.datasets_job import refresh_dataset

    ctx: dict[str, Any] = {}
    assert await datasets_tick.datasets_tick(ctx) == 0
    monkeypatch.setattr(get_settings(), "datasets_enabled", False)
    assert await datasets_tick.datasets_tick(ctx) == -1
    assert await refresh_dataset(ctx, "infra.tor_exits") == "skipped"


async def test_installable_package_with_datasets_is_rejected(admin: Client) -> None:
    data = zip_of(sources=[SOURCE], datasets=[DATASET])
    r = await upload(admin, data, accept_terms=True)
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["detail"] == "package_invalid"
    assert "datasets" in r.text
    listed = (await admin.get("/api/admin/packages")).json()["packages"]
    assert all(p["id"] != "acme" for p in listed)
    # el mismo paquete sin conjuntos se instala
    ok = await upload(admin, zip_of(sources=[SOURCE]), accept_terms=True)
    assert ok.status_code == 201, ok.text
