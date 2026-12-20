"""Administración de servidores remotos (F6 · E3): alta, cambios, baja, manifiesto y prueba.

Solo admin, con CSRF; el token nunca sale (ni en respuestas, ni en la auditoría, ni en errores).
"""

import json
from typing import Any

import httpx
import pytest
import respx
from cryptography.exceptions import InvalidTag
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms import remote_tokens
from rastro_api.db.base import get_engine
from rastro_api.db.remote_models import RemoteServer
from rastro_api.routers import admin_remote
from rastro_api.routers.common import master_key
from tests.conftest import AuditReader, Client, MakeClient, new_client
from tests.remote_fixtures import (
    CORREOS,
    SALUDO,
    TOKEN,
    URL,
    create_server,
    manifest,
    mock_manifest,
    server_with_manifest,
)

BASE = "/api/admin/remote-servers"
MANY = [{**SALUDO, "id": f"t{i}"} for i in range(201)]


async def test_permisos_y_csrf(admin: Client, anon: Client, make_user: MakeClient) -> None:
    server = await create_server(admin)
    sid = server["id"]
    calls = [
        ("get", BASE, None),
        ("post", BASE, {"name": "otro", "url": URL, "token": TOKEN}),
        ("patch", f"{BASE}/{sid}", {"enabled": False}),
        ("delete", f"{BASE}/{sid}", None),
        ("post", f"{BASE}/{sid}/manifest", None),
        ("post", f"{BASE}/{sid}/test", None),
    ]
    for role in ("analyst", "viewer", "auditor"):
        c = await make_user(f"u_{role}", role)
        for method, url, body in calls:
            assert (await c.request(method, url, json=body)).status_code == 403, (role, url)
        await c.aclose()
    for method, url, body in calls:
        assert (await anon.request(method, url, json=body)).status_code == 401, url
    r = await admin.post(
        BASE, json={"name": "sin_csrf", "url": URL, "token": TOKEN}, headers={"X-Rastro-CSRF": ""}
    )
    assert r.status_code == 403 and r.json() == {"detail": "csrf"}


async def test_alta_lista_y_token_que_nunca_sale(admin: Client, audit_log: AuditReader) -> None:
    created = await create_server(admin)
    assert created["name"] == "ejemplo" and created["kind"] == "rastro"
    assert created["has_token"] is True and created["enabled"] is True
    assert created["manifest"] is None and created["transforms"] == []
    listed = (await admin.get(BASE)).json()
    assert [s["id"] for s in listed] == [created["id"]]
    for payload in (created, listed):
        assert TOKEN not in json.dumps(payload)
    [entry] = await audit_log(action="remote_server.created")
    assert entry["target"] == "ejemplo" and TOKEN not in json.dumps(entry)
    async with AsyncSession(get_engine()) as db:
        row = await db.scalar(select(RemoteServer))
        assert row is not None and TOKEN not in row.token_enc


@pytest.mark.parametrize(
    "body",
    [
        {"name": "Mayus", "url": URL, "token": TOKEN},
        {"name": "x" * 33, "url": URL, "token": TOKEN},
        {"name": "ok", "url": "ftp://x.example", "token": TOKEN},
        {"name": "ok", "url": "https://u:p@x.example", "token": TOKEN},
        {"name": "ok", "url": URL, "token": "corto"},
        {"name": "ok", "url": URL, "token": TOKEN + "\r\nX: y"},
        {"name": "ok", "url": URL, "token": TOKEN + " espacio"},
        {"name": "ok", "kind": "trx", "url": URL, "token": "corto"},  # trx: opcional, no corto
        {"name": "ok", "kind": "rastro", "url": URL},  # rastro: token obligatorio
        {"name": "ok", "url": URL, "token": TOKEN, "extra": 1},
    ],
)
async def test_alta_invalida(admin: Client, body: dict[str, Any]) -> None:
    r = await admin.post(BASE, json=body)
    assert r.status_code == 422, r.text
    assert TOKEN not in r.text


async def test_nombre_repetido(admin: Client) -> None:
    await create_server(admin)
    r = await admin.post(BASE, json={"name": "ejemplo", "url": URL, "token": TOKEN})
    assert (r.status_code, r.json()["detail"]) == (409, "name_taken")


async def test_cambiar_y_borrar(admin: Client, audit_log: AuditReader) -> None:
    sid = (await create_server(admin))["id"]
    nuevo = "OTRO-token-secreto-abcdefghijklmnop"
    r = await admin.patch(
        f"{BASE}/{sid}", json={"url": "https://nuevo.example/", "token": nuevo, "enabled": False}
    )
    assert r.status_code == 200, r.text
    assert r.json()["url"] == "https://nuevo.example" and r.json()["enabled"] is False
    [entry] = await audit_log(action="remote_server.updated")
    assert entry["details"]["token_changed"] is True and nuevo not in json.dumps(entry)
    with respx.mock() as mock:
        route = mock_manifest(mock, url="https://nuevo.example")
        await admin.post(f"{BASE}/{sid}/manifest")
    assert route.calls[0].request.headers["Authorization"] == f"Bearer {nuevo}"
    assert (await admin.patch(f"{BASE}/{sid}", json={"token": "x"})).status_code == 422
    assert (await admin.delete(f"{BASE}/{sid}")).status_code == 204
    assert (await admin.delete(f"{BASE}/{sid}")).status_code == 404
    assert (await admin.patch(f"{BASE}/no-es-uuid", json={})).status_code == 404
    assert len(await audit_log(action="remote_server.deleted")) == 1


async def test_leer_manifiesto_guarda_y_avisa(admin: Client, audit_log: AuditReader) -> None:
    sid = (await create_server(admin))["id"]
    bad = {**SALUDO, "id": "sin_activo"}
    bad.pop("active")
    with respx.mock() as mock:
        route = mock_manifest(mock, manifest(SALUDO, CORREOS, bad))
        r = await admin.post(f"{BASE}/{sid}/manifest")
    assert r.status_code == 200, r.text
    assert route.calls[0].request.headers["Authorization"] == f"Bearer {TOKEN}"
    body = r.json()
    assert body["transforms"] == ["dominio_a_saludo", "dominio_a_correos"]
    assert len(body["warnings"]) == 1 and "sin_activo" in body["warnings"][0]
    assert "sin_activo" in body["manifest_error"] and body["manifest_read_at"]
    [entry] = await audit_log(action="remote_server.manifest_read")
    assert entry["details"]["rejected"] == 1 and TOKEN not in json.dumps(entry)
    assert TOKEN not in r.text


@pytest.mark.parametrize(
    ("response", "needle"),
    [
        (httpx.Response(401, json={"error": "no"}), "token del servidor remoto rechazado"),
        (httpx.Response(500, json={"error": "x"}), "500"),
        (httpx.Response(200, json=manifest(protocol="otro/1")), "protocolo"),
        (httpx.Response(200, content=b"x" * (1024 * 1024 + 10)), "1 MiB"),
        (
            httpx.Response(200, json=manifest(*[{**SALUDO, "id": f"t{i}"} for i in range(201)])),
            "200",
        ),
    ],
)
async def test_manifiesto_rechazado_conserva_el_anterior(
    admin: Client, response: httpx.Response, needle: str
) -> None:
    sid = (await server_with_manifest(admin))["id"]
    with respx.mock() as mock:
        mock_manifest(mock, response)
        r = await admin.post(f"{BASE}/{sid}/manifest")
    assert (r.status_code, r.json()["detail"]) == (422, "manifest_rejected")
    assert needle in r.json()["info"] and TOKEN not in r.text
    [server] = (await admin.get(BASE)).json()
    assert server["transforms"] == ["dominio_a_saludo", "dominio_a_correos"]
    assert needle in server["manifest_error"]


async def test_probar_no_guarda_nada(admin: Client) -> None:
    sid = (await create_server(admin))["id"]
    with respx.mock() as mock:
        mock_manifest(mock)
        r = await admin.post(f"{BASE}/{sid}/test")
    assert r.json() == {"ok": True, "status": 200, "error": None, "transforms": 2, "warnings": []}
    with respx.mock() as mock:
        mock_manifest(mock, httpx.Response(401))
        r = await admin.post(f"{BASE}/{sid}/test")
    assert r.json()["ok"] is False and r.json()["status"] == 401
    [server] = (await admin.get(BASE)).json()
    assert server["manifest"] is None and server["manifest_read_at"] is None


async def test_ssrf_red_interna_bloqueada_salvo_egress_allow(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    sid = (await create_server(admin, url="http://10.1.2.3:8090"))["id"]
    with respx.mock(assert_all_called=False) as mock:
        route = mock_manifest(mock, url="http://10.1.2.3:8090")
        r = await admin.post(f"{BASE}/{sid}/manifest")
        t = await admin.post(f"{BASE}/{sid}/test")
    assert r.status_code == 422 and "destino bloqueado" in r.json()["info"]
    assert t.json()["ok"] is False and "destino bloqueado" in t.json()["error"]
    assert route.call_count == 0
    monkeypatch.setattr(admin_remote, "egress_allow", lambda: ("10.0.0.0/8",))
    with respx.mock() as mock:
        mock_manifest(mock, url="http://10.1.2.3:8090")
        r = await admin.post(f"{BASE}/{sid}/manifest")
    assert r.status_code == 200, r.text


async def test_cliente_sin_sesion_no_ve_nada() -> None:
    async with new_client() as c:
        assert (await c.get(BASE)).status_code == 401


async def test_rotar_la_clave_maestra_vuelve_a_cifrar_los_tokens(admin: Client) -> None:
    await create_server(admin)
    new = b"\x07" * 32
    async with AsyncSession(get_engine()) as db:
        assert await remote_tokens.rotate_master(db, master_key(), new) == 1
        await db.commit()
        row = await db.scalar(select(RemoteServer))
        assert row is not None and remote_tokens.decrypt_token(new, row) == TOKEN
        with pytest.raises(InvalidTag):
            remote_tokens.decrypt_token(master_key(), row)
