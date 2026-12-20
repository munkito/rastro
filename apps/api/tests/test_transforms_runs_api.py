"""Lanzar ejecuciones: permisos, aplicabilidad, base jurídica, disclaimer, clave, cuota y
auditoría (F2-03, F2-05, F2-07, F2-10, F2-15)."""

import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.base import get_engine
from rastro_api.db.transform_models import TransformRun, TransformSettings
from rastro_api.main import app
from tests.conftest import AuditReader, Client, MakeClient
from tests.graph_api_helpers import add, new_graph, post_ok
from tests.transform_fixtures import demo_registry


@pytest.fixture(autouse=True)
def demo(tmp_path: Path) -> Iterator[None]:
    old = app.state.transforms
    app.state.transforms = demo_registry(tmp_path)
    yield
    app.state.transforms = old


async def graph_with(client: Client, *items: tuple[str, str]) -> tuple[str, str, list[str]]:
    case_id, gid = await new_graph(client)
    ids = []
    for type_id, value in items:
        res = await post_ok(client, gid, len(ids), add(value, type_id=type_id))
        ids += [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    return case_id, gid, ids


async def start(client: Client, gid: str, tid: str, ids: list[str], **kw: Any) -> Any:
    return await client.post(
        f"/api/graphs/{gid}/runs", json={"transform_id": tid, "entity_ids": ids, **kw}
    )


async def test_lista_aplicables_por_herencia(admin: Client) -> None:
    r = await admin.get(
        "/api/transforms", params={"type": ["rastro.MXRecord", "rastro.IPv4Address"]}
    )
    by_id = {t["id"]: t for t in r.json()}
    assert by_id["demo.x.dns_to_ip"]["applies_to"] == ["rastro.MXRecord"]
    assert by_id["demo.x.any"]["applies_to"] == ["rastro.MXRecord", "rastro.IPv4Address"]
    assert "demo.x.personal" not in by_id
    assert by_id["demo.x.dns_to_ip"]["settings"] == {"n": {"type": "integer", "default": 2}}
    assert by_id["demo.x.dns_to_ip"]["active"] is False


async def test_lanzar_crea_jobs_encola_y_audita(admin: Client, audit_log: AuditReader) -> None:
    case_id, gid, ids = await graph_with(admin, ("rastro.DNSName", "www.ejemplo.com"))
    r = await start(admin, gid, "demo.x.dns_to_ip", ids, limit=50, settings={"n": 3})
    assert r.status_code == 202, r.text
    run = r.json()
    assert run["status"] == "queued" and run["total"] == 1 and run["limit"] == 50
    assert [j["input_entity_id"] for j in run["jobs"]] == ids
    assert await app.state.redis.exists(f"arq:job:tj:{run['jobs'][0]['id']}")
    [entry] = await audit_log(action="transform.run")
    assert entry["case_id"] == case_id and entry["target"] == "demo.x.dns_to_ip"
    assert entry["details"]["version"] == "1.0.0"
    assert entry["details"]["input_entity_ids"] == ids
    got = await admin.get(f"/api/runs/{run['id']}")
    assert got.status_code == 200 and got.json()["jobs"][0]["status"] == "queued"


@pytest.mark.parametrize(
    ("kw", "code"),
    [
        ({"limit": 13}, "invalid_limit"),
        ({"settings": {"otro": 1}}, "unknown_setting"),
        ({"settings": {"n": "tres"}}, "invalid_setting"),
        ({"settings": {"n": True}}, "invalid_setting"),
    ],
)
async def test_peticiones_invalidas(admin: Client, kw: dict[str, Any], code: str) -> None:
    _, gid, ids = await graph_with(admin, ("rastro.DNSName", "www.ejemplo.com"))
    r = await start(admin, gid, "demo.x.dns_to_ip", ids, **kw)
    assert (r.status_code, r.json()["detail"]) == (422, code)


async def test_entidad_ajena_o_no_aplicable(admin: Client) -> None:
    _, gid, ids = await graph_with(admin, ("rastro.IPv4Address", "192.0.2.1"))
    _, _, other = await graph_with(admin, ("rastro.DNSName", "a.ejemplo.com"))
    r = await start(admin, gid, "demo.x.dns_to_ip", ids)
    assert (r.status_code, r.json()["detail"]) == (422, "not_applicable")
    r = await start(admin, gid, "demo.x.dns_to_ip", other)
    assert (r.status_code, r.json()["detail"]) == (422, "entity_not_found")
    r = await start(admin, gid, "demo.x.dns_to_ip", ["no-es-un-uuid"])
    assert r.status_code == 422
    r = await start(admin, gid, "demo.x.nada", ids)
    assert (r.status_code, r.json()["detail"]) == (404, "transform_not_found")


async def test_permisos(admin: Client, make_user: MakeClient) -> None:
    _, gid, ids = await graph_with(admin, ("rastro.DNSName", "www.ejemplo.com"))
    viewer = await make_user("vera", "viewer")
    stranger = await make_user("sam")
    assert (await start(viewer, gid, "demo.x.dns_to_ip", ids)).status_code == 404
    assert (await start(stranger, gid, "demo.x.dns_to_ip", ids)).status_code == 404
    run = (await start(admin, gid, "demo.x.dns_to_ip", ids)).json()
    assert (await stranger.get(f"/api/runs/{run['id']}")).status_code == 404
    assert (await stranger.post(f"/api/runs/{run['id']}/cancel")).status_code == 404


@pytest.mark.parametrize("patch", [{"status": "closed"}, {"review_date": "2020-01-01"}])
async def test_datos_personales_exigen_base_juridica_valida(
    admin: Client, audit_log: AuditReader, patch: dict[str, str]
) -> None:
    case_id, gid, ids = await graph_with(admin, ("rastro.Domain", "ejemplo.com"))
    assert (await start(admin, gid, "demo.x.personal", ids)).status_code == 202
    assert (await admin.patch(f"/api/cases/{case_id}", json=patch)).status_code == 200
    r = await start(admin, gid, "demo.x.personal", ids)
    assert (r.status_code, r.json()["detail"]) == (403, "legal_basis_required")
    [entry] = await audit_log(action="transform.rejected")
    assert entry["case_id"] == case_id and entry["details"]["reason"] == "legal_basis_required"


async def test_disclaimer_y_clave(admin: Client, audit_log: AuditReader) -> None:
    _, gid, ids = await graph_with(admin, ("rastro.Domain", "ejemplo.com"))
    r = await start(admin, gid, "demo.x.disclaimer", ids)
    assert (r.status_code, r.json()["detail"]) == (428, "disclaimer_required")
    assert r.json()["info"] == "Acepto las condiciones de la fuente"
    assert (
        await start(admin, gid, "demo.x.disclaimer", ids, disclaimer_accepted=True)
    ).status_code == 202
    r = await start(admin, gid, "demo.x.keyed", ids)
    assert (r.status_code, r.json()["detail"]) == (409, "api_key_missing")


async def test_cuota_del_usuario(admin: Client) -> None:
    _, gid, ids = await graph_with(admin, ("rastro.Domain", "a.com"), ("rastro.Domain", "b.com"))
    async with AsyncSession(get_engine()) as db:
        db.add(TransformSettings(transform_id="demo.x.any", settings={}, user_daily_quota=3))
        await db.commit()
    assert (await start(admin, gid, "demo.x.any", ids)).status_code == 202
    r = await start(admin, gid, "demo.x.any", ids)
    assert (r.status_code, r.json()["detail"], r.json()["info"]) == (429, "quota_exceeded", "day:3")
    listed = {t["id"]: t for t in (await admin.get("/api/transforms")).json()}
    assert listed["demo.x.any"]["quota"] == {
        "daily": 3,
        "monthly": None,
        "used": {"day": 2, "month": 2},
    }


async def test_cancelar(admin: Client) -> None:
    _, gid, ids = await graph_with(admin, ("rastro.Domain", "a.com"))
    run = (await start(admin, gid, "demo.x.any", ids)).json()
    r = await admin.post(f"/api/runs/{run['id']}/cancel")
    assert r.status_code == 202 and r.json() == {"status": "cancelled"}
    assert await app.state.redis.get(f"run:{run['id']}:cancel") == b"1"
    got = (await admin.get(f"/api/runs/{run['id']}")).json()
    assert got["status"] == "cancelled" and got["jobs"][0]["status"] == "cancelled"


# --- F16: los settings que son URL los fija solo el admin ---------------------------------------


async def _run_settings(run_id: str) -> dict[str, Any]:
    async with AsyncSession(get_engine()) as db:
        run = await db.get(TransformRun, uuid.UUID(run_id))
        assert run is not None
        return dict(run.settings)


async def test_resolver_setting_is_admin_only_for_runs(admin: Client) -> None:
    _, gid, ids = await graph_with(admin, ("rastro.DNSName", "www.ejemplo.com"))
    bad = {"resolver": "http://127.0.0.1:1/x"}
    r = await start(admin, gid, "core.dns.domain_to_ipv4", ids, settings=bad)
    assert (r.status_code, r.json()["detail"]) == (403, "admin_only_setting")
    r = await start(admin, gid, "core.dns.domain_to_ipv4", ids)
    assert r.status_code == 202
    assert await _run_settings(r.json()["id"]) == {
        "resolver": "https://cloudflare-dns.com/dns-query"
    }


async def test_unknown_key_wins_over_admin_only(admin: Client) -> None:
    """Una clave desconocida da 422 aunque venga después de una `admin_only`."""
    _, gid, ids = await graph_with(admin, ("rastro.DNSName", "otra.ejemplo.com"))
    bad = {"resolver": "https://x.example/dns", "extra": True}
    r = await start(admin, gid, "core.dns.domain_to_ipv4", ids, settings=bad)
    assert (r.status_code, r.json()["detail"]) == (422, "unknown_setting")


async def test_admin_set_resolver_is_used_and_not_overridable(admin: Client) -> None:
    url = "https://doh.ejemplo.net/dns-query"
    r = await admin.put(
        "/api/admin/transforms/core.dns.domain_to_ipv4", json={"settings": {"resolver": url}}
    )
    assert r.status_code == 200, r.text
    _, gid, ids = await graph_with(admin, ("rastro.DNSName", "www.ejemplo.com"))
    r = await start(admin, gid, "core.dns.domain_to_ipv4", ids)
    assert r.status_code == 202 and await _run_settings(r.json()["id"]) == {"resolver": url}
    other = {"resolver": "http://10.0.0.1/"}
    r = await start(admin, gid, "core.dns.domain_to_ipv4", ids, settings=other)
    assert r.status_code == 403
