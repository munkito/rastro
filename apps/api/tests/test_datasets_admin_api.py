"""Administración de conjuntos de datos (docs/api/F6b-1.md §2): listado, ficha, «Actualizar ahora»,
«Vaciar», interruptor propio y settings, con su auditoría (sin valores)."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import respx

from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.main import app
from rastro_api.settings import get_settings
from rastro_worker.datasets_job import refresh_dataset
from tests.conftest import AuditReader, Client, MakeClient
from tests.dataset_fixtures import CSV, URL, registry_in, wipe_datasets


@pytest.fixture(autouse=True)
async def registry(
    clean: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[DatasetRegistry]:
    await wipe_datasets()
    reg = registry_in(tmp_path / "plugins")
    # a mano: monkeypatch sobre `app.state` (un `State` de Starlette) no lo devuelve bien
    old = app.state.datasets
    app.state.datasets = reg
    monkeypatch.setattr(get_settings(), "contact_email_raw", "osint@ejemplo.es")
    yield reg
    app.state.datasets = old


async def _load(registry: DatasetRegistry, tmp_path: Path) -> str:
    """Lo que haría el worker: el job `refresh_dataset` contra la fuente simulada."""
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=CSV.encode())
        return await refresh_dataset({"datasets": registry}, "dtest.lista")


async def test_list_and_get(admin: Client, registry: DatasetRegistry, tmp_path: Path) -> None:
    r = await admin.get("/api/admin/datasets")
    assert r.status_code == 200, r.text
    body = r.json()
    assert [i["id"] for i in body["items"]] == ["dtest.contacto", "dtest.dias", "dtest.lista"]
    assert body["datasets_enabled"] is True
    assert body["contact_email"]["set"] is True
    items = {i["id"]: i for i in body["items"]}
    assert items["dtest.lista"]["state"] == "never" and items["dtest.lista"]["switch"] is False
    assert items["dtest.dias"]["state"] == "off" and items["dtest.dias"]["switch"] is True
    assert items["dtest.dias"]["partitions"]["backfill_days"] == 3
    assert items["dtest.lista"]["partitions"] is None
    assert items["dtest.lista"]["settings"] == [
        {"name": "behavior", "type": "string", "default": "ok", "value": "ok", "description": ""}
    ]
    assert items["dtest.lista"]["source"] == {
        "id": "lista", "license": "CC0", "attribution": "Datos de Lista (CC0)",
        "user_agent": "default",
    }  # fmt: skip
    assert items["dtest.contacto"]["source"]["user_agent"] == "contact"
    # el job del worker descarga y la API lo enseña
    assert await _load(registry, tmp_path) == "ok"
    one = (await admin.get("/api/admin/datasets/dtest.lista")).json()
    assert (one["state"], one["records"], one["generation"]) == ("ok", 2, 1)
    assert one["generation_at"].endswith("Z") and one["next_refresh_at"]
    assert (await admin.get("/api/admin/datasets/dtest.nada")).status_code == 404
    assert (await admin.get("/api/admin/datasets/DTEST.x")).status_code == 422


async def test_only_admin(make_user: MakeClient) -> None:
    analyst = await make_user("ana", role="analyst")
    assert (await analyst.get("/api/admin/datasets")).status_code == 403
    assert (await analyst.post("/api/admin/datasets/dtest.lista/clear")).status_code == 403


async def test_refresh_now(admin: Client, audit_log: AuditReader) -> None:
    r = await admin.post("/api/admin/datasets/dtest.lista/refresh")
    assert r.status_code == 202 and r.json() == {"queued": True}
    again = await admin.post("/api/admin/datasets/dtest.lista/refresh")
    assert again.status_code == 429
    assert again.json()["detail"] == "refresh_too_soon" and 1 <= again.json()["retry_after"] <= 60
    await app.state.redis.delete("dataset:refresh_requested:dtest.lista")
    queued = await admin.post("/api/admin/datasets/dtest.lista/refresh")
    assert queued.status_code == 409 and queued.json()["detail"] == "dataset_running"
    entries = await audit_log(action="dataset.refresh_requested")
    assert entries and entries[0]["target"] == "dtest.lista"
    assert entries[0]["details"]["manual"] is True


async def test_refresh_off_and_contact(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    r = await admin.post("/api/admin/datasets/dtest.dias/refresh")
    assert r.status_code == 409 and r.json() == {"detail": "dataset_off", "reason": "switched_off"}
    monkeypatch.setattr(get_settings(), "contact_email_raw", "")
    r = await admin.post("/api/admin/datasets/dtest.contacto/refresh")
    assert r.status_code == 409 and r.json()["detail"] == "contact_email_missing"
    listed = (await admin.get("/api/admin/datasets")).json()
    assert listed["contact_email"]["set"] is False
    monkeypatch.setattr(get_settings(), "datasets_enabled", False)
    r = await admin.post("/api/admin/datasets/dtest.lista/refresh")
    assert r.json() == {"detail": "dataset_off", "reason": "datasets_off"}


async def test_switch_and_settings(admin: Client, audit_log: AuditReader) -> None:
    r = await admin.patch("/api/admin/datasets/dtest.dias", json={"enabled": True})
    assert r.status_code == 200, r.text
    assert r.json()["enabled"] is True and r.json()["state"] == "never"
    bad = await admin.patch("/api/admin/datasets/dtest.lista", json={"enabled": False})
    assert bad.status_code == 422 and bad.json()["detail"] == "not_switchable"
    cases: list[dict[str, Any]] = [
        {"settings": {"nada": 1}},
        {"settings": {"behavior": 3}},
        {"settings": {"behavior": True}},
    ]
    for body in cases:
        r = await admin.patch("/api/admin/datasets/dtest.lista", json=body)
        assert r.status_code == 422 and r.json()["detail"] == "invalid_setting", r.text
        assert r.json()["setting"] in ("nada", "behavior")
    days = await admin.patch(
        "/api/admin/datasets/dtest.dias", json={"settings": {"backfill_days": 1.5}}
    )
    assert days.status_code == 422
    extra = await admin.patch("/api/admin/datasets/dtest.lista", json={"otro": 1})
    assert extra.status_code == 422
    ok = await admin.patch(
        "/api/admin/datasets/dtest.lista", json={"settings": {"behavior": "token-secreto"}}
    )
    assert ok.status_code == 200 and ok.json()["settings"][0]["value"] == "token-secreto"
    changed = await audit_log(action="dataset.settings_changed")
    assert changed[0]["details"] == {"settings": ["behavior"]}
    assert "token-secreto" not in str(await audit_log())
    switched = await audit_log(action="dataset.enabled_changed")
    assert switched[0]["details"] == {"from": False, "to": True}


async def test_clear(
    admin: Client, registry: DatasetRegistry, tmp_path: Path, audit_log: AuditReader
) -> None:
    await _load(registry, tmp_path)
    r = await admin.post("/api/admin/datasets/dtest.lista/clear")
    assert r.status_code == 200 and r.json() == {"cleared": 2}
    one = (await admin.get("/api/admin/datasets/dtest.lista")).json()
    assert (one["state"], one["records"], one["generation_at"]) == ("never", 0, None)
    entries = await audit_log(action="dataset.cleared")
    assert entries[0]["details"] == {"records": 2}
    refreshed = await audit_log(action="dataset.refreshed")
    assert refreshed and refreshed[0]["details"]["outcome"] == "ok"
