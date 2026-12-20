"""Administración de servidores TRX (F6 · E4): alta sin token, lista de transforms y prueba."""

import json
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms import remote_tokens
from rastro_api.db.base import get_engine
from rastro_api.db.remote_models import RemoteServer
from rastro_api.routers.common import master_key
from tests.conftest import AuditReader, Client, MakeClient
from tests.remote_fixtures import create_server
from tests.trx_fixtures import (
    BASE,
    CORREOS,
    INVERTIR,
    TRX_TOKEN,
    TRX_URL,
    create_trx,
    items,
    trx_with_transforms,
)


async def test_alta_trx_sin_token(admin: Client, audit_log: AuditReader) -> None:
    server = await create_trx(admin)
    assert server["kind"] == "trx" and server["has_token"] is False
    assert server["manifest"] is None and server["transforms"] == []
    [entry] = await audit_log(action="remote_server.created")
    assert entry["details"]["kind"] == "trx"
    async with AsyncSession(get_engine()) as db:
        row = await db.scalar(select(RemoteServer))
        assert row is not None and row.token_enc == ""


async def test_alta_trx_con_token_que_no_sale(admin: Client) -> None:
    server = await create_trx(admin, token=TRX_TOKEN)
    assert server["has_token"] is True and TRX_TOKEN not in json.dumps(server)


async def test_rastro_sigue_exigiendo_token(admin: Client) -> None:
    r = await admin.post(BASE, json={"name": "sin", "kind": "rastro", "url": TRX_URL})
    assert r.status_code == 422
    r = await admin.post(BASE, json={"name": "sin", "url": TRX_URL})
    assert r.status_code == 422
    r = await admin.post(BASE, json={"name": "x", "kind": "otro", "url": TRX_URL})
    assert r.status_code == 422


async def test_lista_de_transforms(admin: Client, audit_log: AuditReader) -> None:
    server = await trx_with_transforms(admin)
    assert server["transforms"] == ["invertir", "correos"]
    [inv, cor] = server["manifest"]["transforms"]
    assert server["manifest"]["protocol"] == "trx"
    assert inv["trx_name"] == "DominioAFraseInvertida" and inv["version"] == "1.0.0"
    assert inv["settings"] == {"fallar": {"type": "boolean", "default": False}}
    assert inv["display_name"] == "Dominio al revés" and inv["timeout"] == 30.0
    assert cor["display_name"] == "correos" and cor["timeout"] == 20.0
    assert server["manifest_error"] is None and server["manifest_read_at"]
    [entry] = await audit_log(action="remote_server.transforms_set")
    assert entry["details"]["transforms"] == ["invertir", "correos"]
    got = {t["id"]: t for t in (await admin.get("/api/transforms?type=rastro.Domain")).json()}
    remote = got["remote.trx.invertir"]
    assert remote["remote"] is True and remote["server"] == "trx"
    assert remote["source"] == "Remoto: trx"
    assert got["remote.trx.correos"]["personal_data"] is True
    # una lista nueva sustituye a la anterior
    r = await admin.put(f"{BASE}/{server['id']}/transforms", json={"transforms": items(CORREOS)})
    assert r.status_code == 200 and r.json()["transforms"] == ["correos"]
    ids = {t["id"] for t in (await admin.get("/api/transforms")).json()}
    assert "remote.trx.invertir" not in ids and "remote.trx.correos" in ids


def _bad(**over: Any) -> dict[str, Any]:
    t = {**INVERTIR, **over}
    return {k: v for k, v in t.items() if v is not None}


@pytest.mark.parametrize(
    ("transforms", "reason"),
    [
        ([_bad(trx_name=None)], "trx_name"),
        ([_bad(trx_name="a/b")], "trx_name"),
        ([_bad(trx_name="../x")], "trx_name"),
        ([_bad(trx_name="x" * 129)], "trx_name"),
        ([_bad(id="Mayus")], "id"),
        ([_bad(active=None)], "active"),
        ([_bad(personal_data="no")], "personal_data"),
        ([_bad(input=["rastro.NoExiste"])], "tipos desconocidos"),
        ([_bad(outputs=["maltego.Phrase"])], "tipos desconocidos"),
        ([_bad(timeout=61)], "timeout"),
        ([_bad(version="1")], "semver"),
        ([_bad(settings={"x": {"type": "lista"}})], "setting x"),
        ([INVERTIR, INVERTIR], "id repetido"),
        (["texto"], "objeto"),
    ],
)
async def test_lista_no_valida(admin: Client, transforms: list[Any], reason: str) -> None:
    server = await trx_with_transforms(admin)
    r = await admin.put(f"{BASE}/{server['id']}/transforms", json={"transforms": transforms})
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["detail"] == "transforms_invalid" and reason in " ".join(body["info"])
    # se conserva la lista anterior
    listed = {s["id"]: s for s in (await admin.get(BASE)).json()}
    assert listed[server["id"]]["transforms"] == ["invertir", "correos"]


async def test_lista_demasiado_larga_o_mal_formada(admin: Client) -> None:
    server = await create_trx(admin)
    url = f"{BASE}/{server['id']}/transforms"
    many = [{**INVERTIR, "id": f"t{i}"} for i in range(201)]
    assert (await admin.put(url, json={"transforms": many})).status_code == 422
    assert (await admin.put(url, json={"transforms": {}})).status_code == 422
    assert (await admin.put(url, json={"transforms": [], "x": 1})).status_code == 422
    r = await admin.put(url, json={"transforms": []})
    assert r.status_code == 200 and r.json()["transforms"] == []


async def test_lista_y_manifiesto_segun_el_tipo(admin: Client) -> None:
    rastro = await create_server(admin)
    r = await admin.put(f"{BASE}/{rastro['id']}/transforms", json={"transforms": items()})
    assert (r.status_code, r.json()["detail"]) == (409, "not_trx")
    trx = await create_trx(admin)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(f"{TRX_URL}/manifest").mock(return_value=httpx.Response(200))
        r = await admin.post(f"{BASE}/{trx['id']}/manifest")
    assert route.call_count == 0
    assert (r.status_code, r.json()["detail"]) == (409, "trx_no_manifest")
    assert "PUT" in r.json()["info"]
    r = await admin.put(f"{BASE}/00000000-0000-0000-0000-000000000000/transforms", json={})
    assert r.status_code in (404, 422)


async def test_permisos(admin: Client, anon: Client, make_user: MakeClient) -> None:
    server = await create_trx(admin)
    url = f"{BASE}/{server['id']}/transforms"
    c = await make_user("u_analyst", "analyst")
    assert (await c.put(url, json={"transforms": []})).status_code == 403
    await c.aclose()
    assert (await anon.put(url, json={"transforms": []})).status_code == 401
    r = await admin.put(url, json={"transforms": []}, headers={"X-Rastro-CSRF": ""})
    assert r.status_code == 403


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(200, text="hola"), {"ok": True, "status": 200, "error": None}),
        (httpx.Response(404), {"ok": True, "status": 404, "error": None}),
        (
            httpx.Response(401),
            {"ok": False, "status": 401, "error": "token del servidor remoto rechazado"},
        ),
        (
            httpx.Response(503),
            {"ok": False, "status": 503, "error": "el servidor TRX respondió 503"},
        ),
    ],
)
async def test_probar_trx(
    admin: Client, response: httpx.Response, expected: dict[str, Any]
) -> None:
    server = await trx_with_transforms(admin, token=TRX_TOKEN)
    with respx.mock() as mock:
        route = mock.get(TRX_URL).mock(return_value=response)
        r = await admin.post(f"{BASE}/{server['id']}/test")
    assert r.status_code == 200
    assert r.json() == {**expected, "transforms": 2}
    assert route.calls[0].request.headers["Authorization"] == f"Bearer {TRX_TOKEN}"
    assert route.calls[0].request.method == "GET"


async def test_probar_trx_sin_token_no_manda_cabecera(admin: Client) -> None:
    server = await create_trx(admin)
    with respx.mock() as mock:
        route = mock.get(TRX_URL).mock(return_value=httpx.Response(200))
        r = await admin.post(f"{BASE}/{server['id']}/test")
    assert r.json()["ok"] is True and r.json()["transforms"] == 0
    assert "Authorization" not in route.calls[0].request.headers


async def test_ssrf_en_la_prueba(admin: Client) -> None:
    server = await create_trx(admin, url="http://10.1.2.3:8091")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get("http://10.1.2.3:8091").mock(return_value=httpx.Response(200))
        r = await admin.post(f"{BASE}/{server['id']}/test")
    assert route.call_count == 0
    body = r.json()
    assert body["ok"] is False and "destino bloqueado" in body["error"]


async def test_rotar_la_clave_con_un_trx_sin_token(admin: Client) -> None:
    await create_trx(admin)
    await create_server(admin, "con_token")
    new = b"\x07" * 32
    async with AsyncSession(get_engine()) as db:
        assert await remote_tokens.rotate_master(db, master_key(), new) == 1
        rows = {r.name: r for r in (await db.scalars(select(RemoteServer))).all()}
        assert rows["trx"].token_enc == ""
        assert remote_tokens.decrypt_token(new, rows["trx"]) == ""
        await db.rollback()
