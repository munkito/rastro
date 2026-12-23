"""Administración de transforms y claves de API (F2-14)."""

import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.secrets import keys
from rastro_api.db.base import get_engine
from rastro_api.main import app
from rastro_api.routers.common import master_key
from tests.conftest import AuditReader, Client, MakeClient
from tests.graph_api_helpers import add, new_graph, post_ok
from tests.transform_fixtures import demo_registry

SECRET = "SUPERSECRETO-f2-14-xyz"


@pytest.fixture(autouse=True)
def demo(tmp_path: Path) -> Iterator[None]:
    old = app.state.transforms
    app.state.transforms = demo_registry(tmp_path)
    yield
    app.state.transforms = old


@pytest.fixture(autouse=True)
async def clean_keys(started_app: None) -> None:
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM api_keys"))


async def listing(admin: Client) -> dict[str, Any]:
    r = await admin.get("/api/admin/transforms")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def by_id(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {i["id"]: i for i in items}


async def test_permisos(anon: Client, make_user: MakeClient) -> None:
    calls = [
        ("get", "/api/admin/transforms", None),
        ("put", "/api/admin/packages/demo", {"enabled": False}),
        ("put", "/api/admin/transforms/demo.x.any", {"enabled": False}),
        ("get", "/api/admin/api-keys", None),
        ("put", "/api/admin/api-keys", {"source_id": "demokey", "secret": "x"}),
        ("delete", "/api/admin/api-keys/demokey", None),
    ]
    for role in ("analyst", "viewer"):
        c = await make_user(f"u_{role}", role)
        for method, url, body in calls:
            r = await c.request(method, url, json=body)
            assert r.status_code == 403, (role, url)
    for method, url, body in calls:
        assert (await anon.request(method, url, json=body)).status_code == 401, url
    assert (await anon.get("/api/me/api-keys")).status_code == 401


async def test_lista_paquetes_y_transforms(admin: Client) -> None:
    data = await listing(admin)
    pk = by_id(data["packages"])
    assert pk["demo"] == {
        "id": "demo",
        "name": "Demo",
        "version": "1.0.0",
        "enabled": True,
        "enabled_by_default": True,
        "disclaimer": None,
    }
    assert "core" in pk
    t = by_id(data["transforms"])
    assert t["demo.x.dns_to_ip"]["settings_schema"] == {"n": {"type": "integer", "default": 2}}
    assert t["demo.x.personal"]["personal_data"] is True
    assert t["demo.x.personal"]["active"] is True and t["demo.x.keyed"]["active"] is False
    assert t["demo.x.keyed"]["requires_api_key"] == "demokey"
    assert t["demo.x.keyed"]["package"] == "demo" and t["demo.x.keyed"]["enabled"] is True


async def test_desactivar_paquete_oculta_y_bloquea(admin: Client) -> None:
    case_id, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("ejemplo.com", type_id="rastro.Domain"))
    ids = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    r = await admin.put("/api/admin/packages/demo", json={"enabled": False})
    assert r.status_code == 200, r.text
    listed = {t["id"] for t in (await admin.get("/api/transforms")).json()}
    assert not any(i.startswith("demo.") for i in listed) and listed  # core sigue
    data = await listing(admin)
    assert by_id(data["packages"])["demo"]["enabled"] is False
    assert all(not t["enabled"] for t in data["transforms"] if t["package"] == "demo")
    run = await admin.post(
        f"/api/graphs/{gid}/runs", json={"transform_id": "demo.x.personal", "entity_ids": ids}
    )
    assert run.status_code == 404
    await admin.put("/api/admin/packages/demo", json={"enabled": True})
    assert "demo.x.personal" in {t["id"] for t in (await admin.get("/api/transforms")).json()}
    assert case_id


async def test_desactivar_un_transform(admin: Client, audit_log: AuditReader) -> None:
    r = await admin.put("/api/admin/transforms/demo.x.any", json={"enabled": False})
    assert r.status_code == 200, r.text
    t = by_id((await listing(admin))["transforms"])
    assert t["demo.x.any"]["enabled"] is False and t["demo.x.any"]["own_enabled"] is False
    assert t["demo.x.dns_to_ip"]["enabled"] is True
    assert "demo.x.any" not in {x["id"] for x in (await admin.get("/api/transforms")).json()}
    [entry] = await audit_log(action="transform.updated")
    assert entry["target"] == "demo.x.any" and entry["details"] == {"enabled": False}


async def test_ajustes_validos_y_auditados(admin: Client, audit_log: AuditReader) -> None:
    body = {
        "settings": {"n": 5},
        "cache_ttl": 3600,
        "timeout": 30,
        "user_daily_quota": 10,
        "user_monthly_quota": 100,
    }
    r = await admin.put("/api/admin/transforms/demo.x.dns_to_ip", json=body)
    assert r.status_code == 200, r.text
    t = by_id((await listing(admin))["transforms"])["demo.x.dns_to_ip"]
    assert t["settings"] == {"n": 5} and t["cache_ttl"] == 3600 and t["timeout"] == 30
    assert (t["user_daily_quota"], t["user_monthly_quota"]) == (10, 100)
    assert t["enabled"] is True  # no tocar `enabled` lo deja como estaba
    await admin.put("/api/admin/transforms/demo.x.dns_to_ip", json={"user_daily_quota": None})
    t = by_id((await listing(admin))["transforms"])["demo.x.dns_to_ip"]
    assert t["user_daily_quota"] is None and t["user_monthly_quota"] == 100
    assert t["settings"] == {"n": 5}
    assert len(await audit_log(action="transform.updated")) == 2


@pytest.mark.parametrize(
    "body",
    [
        {"settings": {"otro": 1}},
        {"settings": {"n": "tres"}},
        {"settings": {"n": True}},
        {"cache_ttl": -1},
        {"cache_ttl": 30 * 86400 + 1},
        {"timeout": 0},
        {"timeout": 301},
        {"user_daily_quota": 0},
        {"user_monthly_quota": 1_000_001},
        {"enabled": "quizá"},
        {"desconocido": 1},
    ],
)
async def test_ajustes_invalidos(admin: Client, body: dict[str, Any]) -> None:
    r = await admin.put("/api/admin/transforms/demo.x.dns_to_ip", json=body)
    assert r.status_code == 422, r.text
    t = by_id((await listing(admin))["transforms"])["demo.x.dns_to_ip"]
    assert t["settings"] == {} and t["cache_ttl"] is None


async def test_ajuste_cache_ttl_en_los_limites(admin: Client) -> None:
    for ttl in (0, 30 * 86400):
        r = await admin.put("/api/admin/transforms/demo.x.any", json={"cache_ttl": ttl})
        assert r.status_code == 200, r.text


async def test_inexistentes_404(admin: Client) -> None:
    assert (await admin.put("/api/admin/packages/nada", json={"enabled": False})).status_code == 404
    r = await admin.put("/api/admin/transforms/demo.x.nada", json={"enabled": False})
    assert r.status_code == 404


async def test_claves_de_la_organizacion(admin: Client, audit_log: AuditReader) -> None:
    r = await admin.put(
        "/api/admin/api-keys", json={"source_id": "demokey", "secret": SECRET, "daily_quota": 50}
    )
    assert r.status_code == 200, r.text
    assert SECRET not in r.text
    listed = await admin.get("/api/admin/api-keys")
    [k] = listed.json()
    assert k["source_id"] == "demokey" and k["owner"] is None and k["scope"] == "org"
    assert k["daily_quota"] == 50 and k["created_at"]
    assert SECRET not in listed.text and "ciphertext" not in listed.text
    # sustituir no duplica
    await admin.put("/api/admin/api-keys", json={"source_id": "demokey", "secret": SECRET + "2"})
    assert len((await admin.get("/api/admin/api-keys")).json()) == 1
    assert (await admin.delete("/api/admin/api-keys/demokey")).status_code == 204
    assert (await admin.delete("/api/admin/api-keys/demokey")).status_code == 404
    assert (await admin.get("/api/admin/api-keys")).json() == []
    entries = await audit_log()
    actions = [e["action"] for e in entries if e["action"].startswith("api_key.")]
    assert sorted(actions) == ["api_key.deleted", "api_key.set", "api_key.set"]
    assert SECRET not in json.dumps(entries)


@pytest.mark.parametrize(
    "body",
    [
        {"source_id": "no-existe", "secret": "abc"},
        {"source_id": "demokey", "secret": ""},
        {"source_id": "demokey", "secret": "a" * 4097},
        {"source_id": "demokey", "secret": "abc\ndef"},
        {"source_id": "demokey", "secret": "abc\x00"},
        {"source_id": "../x", "secret": "abc"},
        {"source_id": "demokey", "secret": "abc", "scope": "org"},
    ],
)
async def test_clave_invalida(admin: Client, body: dict[str, Any]) -> None:
    r = await admin.put("/api/admin/api-keys", json=body)
    assert r.status_code == 422, r.text
    assert '"input"' not in r.text
    assert (await admin.get("/api/admin/api-keys")).json() == []


async def test_fuente_valida_por_manifiesto(admin: Client) -> None:
    sources = (await admin.get("/api/me/api-key-sources")).json()
    assert "demokey" in sources and "dns" in sources
    r = await admin.put("/api/admin/api-keys", json={"source_id": "dns", "secret": "k"})
    assert r.status_code == 200, r.text


async def test_claves_de_usuario_y_prioridad(
    admin: Client, make_user: MakeClient, audit_log: AuditReader
) -> None:
    ana = await make_user("ana", "analyst")
    other = await make_user("beto", "viewer")
    await admin.put("/api/admin/api-keys", json={"source_id": "demokey", "secret": "ORG-KEY-1"})
    r = await ana.put("/api/me/api-keys", json={"source_id": "demokey", "secret": SECRET})
    assert r.status_code == 200 and SECRET not in r.text
    mine = (await ana.get("/api/me/api-keys")).json()
    assert [(k["source_id"], k["owner"], k["scope"]) for k in mine] == [("demokey", "ana", "user")]
    assert SECRET not in json.dumps(mine)
    assert (await other.get("/api/me/api-keys")).json() == []
    assert len((await admin.get("/api/admin/api-keys")).json()) == 2
    # un analyst no ve ni toca las de la organización con las rutas de usuario
    assert (await other.delete("/api/me/api-keys/demokey")).status_code == 404
    # la del usuario gana
    me = (await ana.get("/api/auth/me")).json()
    async with AsyncSession(get_engine()) as db:
        got = await keys.resolve_key(db, master_key(), "demokey", uuid.UUID(me["id"]))
        assert got is not None and got[1] == SECRET
    assert (await ana.delete("/api/me/api-keys/demokey")).status_code == 204
    async with AsyncSession(get_engine()) as db:
        got = await keys.resolve_key(db, master_key(), "demokey", uuid.UUID(me["id"]))
        assert got is not None and got[1] == "ORG-KEY-1"
    assert SECRET not in json.dumps(await audit_log())


async def test_usuario_no_usa_fuentes_desconocidas(make_user: MakeClient) -> None:
    ana = await make_user("ana", "analyst")
    r = await ana.put("/api/me/api-keys", json={"source_id": "nada", "secret": "x"})
    assert r.status_code == 422
    r = await ana.put("/api/me/api-keys", json={"source_id": "demokey", "secret": "x\ty"})
    assert r.status_code == 422


async def test_el_secreto_no_sale_en_el_listado_de_transforms(admin: Client) -> None:
    await admin.put("/api/admin/api-keys", json={"source_id": "demokey", "secret": SECRET})
    for url in ("/api/admin/transforms", "/api/transforms", "/api/admin/api-keys"):
        assert SECRET not in (await admin.get(url)).text
