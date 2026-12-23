"""F6b-2 (ADR 0016, F6b2-05..08): fuentes con clave, comprobar una clave y aceptar las condiciones
de un paquete apagado por defecto antes de activarlo."""

import hashlib
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import respx
import yaml
from sqlalchemy import text

from rastro_api.core.catalog.service import load_catalog_service
from rastro_api.core.transforms.registry import load_registry
from rastro_api.db.base import get_engine
from rastro_api.main import app
from tests.conftest import AuditReader, Client, MakeClient

ROOT = Path(__file__).resolve().parents[3] / "plugins"
SECRET = "test-key-f6b2-XYZ987"
CHECK_URL = "https://mb-api.abuse.ch/api/v1/"
DISCLAIMER = "Licencia no comercial: las consultas salen a abuse.ch."
TRANSFORM = """
from rastro_sdk import transform


@transform(id="tidemo.abusech.hash", input="rastro.Hash", version="1.0.0", active=False,
           outputs=["rastro.Hash"], source_id="abusech", requires_api_key="abusech",
           disclaimer="Condiciones de abuse.ch")
async def lookup(entity, ctx):
    return []
"""


@pytest.fixture(autouse=True)
def keyed_registry(tmp_path: Path) -> Iterator[None]:
    plugins = tmp_path / "plugins"
    plugins.mkdir()
    (plugins / "core").symlink_to(ROOT / "core")
    pkg = plugins / "tidemo"
    (pkg / "transforms").mkdir(parents=True)
    (pkg / "tests").mkdir()
    (pkg / "transforms" / "t.py").write_text(TRANSFORM, encoding="utf-8")
    manifest = {
        "id": "tidemo",
        "version": "0.1.0",
        "contract": 1,
        "name": "Amenazas demo",
        "author": "a",
        "license": "MIT",
        "enabled_by_default": False,
        "disclaimer": DISCLAIMER,
        "transforms": ["transforms/t.py"],
        "sources": [
            {
                "id": "abusech",
                "auth": "api_key",
                "docs_url": "https://abuse.ch/",
                "license": "No comercial",
                "quota": "Sin cifras",
                "test_call": "tidemo.abusech.hash",
                "key_url": "https://auth.abuse.ch/",
                "key_check": {
                    "method": "POST",
                    "url": CHECK_URL,
                    "auth": {"in": "header", "name": "Auth-Key"},
                    "form": {"query": "get_info", "hash": "0" * 64},
                    "rejected": [401],
                },
            },
            {
                "id": "nocheck",
                "auth": "api_key",
                "docs_url": "https://example.org/",
                "license": "x",
                "test_call": "tidemo.abusech.hash",
            },
        ],
    }
    (pkg / "package.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    old = app.state.transforms
    app.state.transforms = load_registry(load_catalog_service(plugins), plugins)
    yield
    app.state.transforms = old


@pytest.fixture(autouse=True)
async def clean(started_app: None) -> None:
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM api_keys"))
        await conn.execute(text("DELETE FROM packages WHERE id = 'tidemo'"))
    for key in await app.state.redis.keys("rl:keycheck:*"):
        await app.state.redis.delete(key)


def _route(mock: respx.MockRouter, status: int = 200) -> respx.Route:
    return mock.post(CHECK_URL).mock(return_value=httpx.Response(status, json={}))


async def test_lista_de_fuentes_con_clave(admin: Client) -> None:
    r = await admin.get("/api/admin/key-sources")
    assert r.status_code == 200, r.text
    rows = {s["source_id"]: s for s in r.json() if s["package"] == "tidemo"}
    abuse = rows["abusech"]
    assert abuse["key_url"] == "https://auth.abuse.ch/"
    assert abuse["checkable"] is True and abuse["check_cost"] == "none"
    assert abuse["configured"] is False and abuse["package_enabled"] is False
    assert abuse["disclaimer"] == DISCLAIMER
    assert rows["nocheck"]["checkable"] is False and rows["nocheck"]["key_url"] is None
    assert SECRET not in r.text


async def test_comprobar_una_clave_nueva_sin_guardarla(
    admin: Client, audit_log: AuditReader
) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.route(host__regex=r"^(localhost|127\.0\.0\.1|test)$").pass_through()
        route = _route(mock)
        r = await admin.post("/api/admin/api-keys/abusech/check", json={"secret": SECRET})
    assert r.status_code == 200, r.text
    assert r.json() == {"source_id": "abusech", "result": "valid", "stored": False}
    assert route.calls.last.request.headers["Auth-Key"] == SECRET
    assert (await admin.get("/api/admin/api-keys")).json() == []
    events = [e for e in await audit_log(action="api_key.checked")]
    assert events and events[-1]["details"]["result"] == "valid"
    assert SECRET not in str(events)


async def test_comprobar_la_clave_guardada(admin: Client) -> None:
    r = await admin.put("/api/admin/api-keys", json={"source_id": "abusech", "secret": SECRET})
    assert r.status_code == 200, r.text
    with respx.mock(assert_all_called=False) as mock:
        mock.route(host__regex=r"^(localhost|127\.0\.0\.1|test)$").pass_through()
        route = _route(mock, 401)
        r = await admin.post("/api/admin/api-keys/abusech/check", json={})
    assert r.json() == {"source_id": "abusech", "result": "rejected", "stored": True}
    assert route.calls.last.request.headers["Auth-Key"] == SECRET


async def test_errores(admin: Client) -> None:
    assert (await admin.post("/api/admin/api-keys/abusech/check", json={})).status_code == 404
    r = await admin.post("/api/admin/api-keys/nocheck/check", json={"secret": SECRET})
    assert r.status_code == 422 and r.json()["detail"] == "no_key_check"
    r = await admin.post("/api/admin/api-keys/nope/check", json={"secret": SECRET})
    assert r.status_code == 422 and r.json()["detail"] == "unknown_source"
    r = await admin.post("/api/admin/api-keys/abusech/check", json={"secret": "a\nb"})
    assert r.status_code == 422 and SECRET not in r.text


async def test_solo_admin(make_user: MakeClient) -> None:
    c = await make_user("f6b2_analyst", "analyst")
    assert (await c.get("/api/admin/key-sources")).status_code == 403
    r = await c.post("/api/admin/api-keys/abusech/check", json={"secret": SECRET})
    assert r.status_code == 403


async def test_limite_de_comprobaciones(admin: Client) -> None:
    from rastro_api.routers import admin_key_check

    codes = []
    with respx.mock(assert_all_called=False) as mock:
        mock.route(host__regex=r"^(localhost|127\.0\.0\.1|test)$").pass_through()
        _route(mock)
        for _ in range(admin_key_check.CHECKS_PER_MINUTE + 1):
            r = await admin.post("/api/admin/api-keys/abusech/check", json={"secret": SECRET})
            codes.append(r.status_code)
    assert codes[:-1] == [200] * admin_key_check.CHECKS_PER_MINUTE and codes[-1] == 429


async def test_activar_paquete_exige_aceptar_condiciones(
    admin: Client, audit_log: AuditReader
) -> None:
    r = await admin.put("/api/admin/packages/tidemo", json={"enabled": True})
    assert r.status_code == 422 and r.json()["detail"] == "terms_not_accepted"
    pkgs = {p["id"]: p for p in (await admin.get("/api/admin/transforms")).json()["packages"]}
    assert pkgs["tidemo"]["enabled"] is False and pkgs["tidemo"]["disclaimer"] == DISCLAIMER
    r = await admin.put("/api/admin/packages/tidemo", json={"enabled": True, "accept_terms": True})
    assert r.status_code == 200, r.text
    ev = (await audit_log(action="package.terms_accepted"))[-1]
    assert ev["target"] == "tidemo"
    assert ev["details"]["text_sha256"] == hashlib.sha256(DISCLAIMER.encode()).hexdigest()
    # apagar no pide nada
    r = await admin.put("/api/admin/packages/tidemo", json={"enabled": False})
    assert r.status_code == 200


async def test_paquete_sin_aviso_no_pide_condiciones(admin: Client) -> None:
    r = await admin.put("/api/admin/packages/core", json={"enabled": True})
    assert r.status_code == 200, r.text
