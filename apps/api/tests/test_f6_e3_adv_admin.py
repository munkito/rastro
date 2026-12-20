"""Adversarial (caja negra) de la administración de remotos (F6-12, F6-16): roles, CSRF,
validación y token que no sale en respuestas, auditoría ni registros."""

import json
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from rastro_api.db.base import get_engine
from tests.conftest import AuditReader, Client, MakeClient, new_client
from tests.f6_e3_adv_support import (
    TOKEN,
    URL,
    add_server,
    manifest,
    new_server,
    read_manifest,
    remote,
    tdef,
)

BASE = "/api/admin/remote-servers"


# ---------- roles, sesión y CSRF ----------


@pytest.mark.parametrize("role", ["analyst", "viewer", "auditor"])
async def test_otros_roles_reciben_403_en_todas_las_rutas(
    make_user: MakeClient, admin: Client, role: str
) -> None:
    sid = await new_server(admin)
    c = await make_user(f"u_{role}", role)
    calls = [
        ("get", BASE, None),
        ("post", BASE, {"name": "otro", "kind": "rastro", "url": URL, "token": TOKEN}),
        ("patch", f"{BASE}/{sid}", {"enabled": False}),
        ("delete", f"{BASE}/{sid}", None),
        ("post", f"{BASE}/{sid}/manifest", None),
        ("post", f"{BASE}/{sid}/test", None),
    ]
    for method, url, body in calls:
        r = await c.request(method, url, json=body)
        assert r.status_code == 403, (role, method, url, r.text)
        assert TOKEN not in r.text
    assert len((await admin.get(BASE)).json()) == 1


async def test_sin_sesion_recibe_401(anon: Client, admin: Client) -> None:
    sid = await new_server(admin)
    for method, url in [
        ("get", BASE),
        ("post", BASE),
        ("patch", f"{BASE}/{sid}"),
        ("delete", f"{BASE}/{sid}"),
        ("post", f"{BASE}/{sid}/manifest"),
        ("post", f"{BASE}/{sid}/test"),
    ]:
        r = await anon.request(method, url, json={})
        assert r.status_code == 401, (method, url)


async def test_sin_csrf_las_escrituras_dan_403(admin: Client) -> None:
    sid = await new_server(admin)
    nocsrf = httpx.AsyncClient(
        transport=admin._transport,
        base_url="https://test",
        cookies=admin.cookies,
    )
    async with nocsrf as c:
        body = {"name": "otro", "kind": "rastro", "url": URL, "token": TOKEN}
        assert (await c.post(BASE, json=body)).status_code == 403
        assert (await c.patch(f"{BASE}/{sid}", json={"enabled": False})).status_code == 403
        assert (await c.delete(f"{BASE}/{sid}")).status_code == 403
        assert (await c.post(f"{BASE}/{sid}/manifest")).status_code == 403
    assert len((await admin.get(BASE)).json()) == 1


async def test_get_sin_csrf_de_admin_funciona_y_sin_token(admin: Client) -> None:
    await new_server(admin)
    async with httpx.AsyncClient(
        transport=admin._transport,
        base_url="https://test",
        cookies=admin.cookies,
    ) as c:
        r = await c.get(BASE)
    assert r.status_code == 200
    assert TOKEN not in r.text
    assert r.json()[0]["has_token"] is True and "token" not in r.json()[0]


# ---------- nombre ----------

BAD_NAMES = [
    "",
    "A",
    "Abc",
    "con-guion",
    "con.punto",
    "con espacio",
    "x" * 33,
    "ñandú",
    "a\nb",
    "a/b",
    " a",
    "a ",
]


@pytest.mark.parametrize("name", BAD_NAMES, ids=repr)
async def test_nombre_invalido_da_422_sin_eco_del_token(admin: Client, name: str) -> None:
    r = await add_server(admin, name)
    assert r.status_code == 422
    assert TOKEN not in r.text
    assert (await admin.get(BASE)).json() == []


@pytest.mark.parametrize("name", ["a", "0", "_", "x" * 32, "a_b_9"])
async def test_nombre_valido_en_los_bordes(admin: Client, name: str) -> None:
    assert (await add_server(admin, name)).status_code == 201


async def test_nombre_duplicado_da_409_name_taken(admin: Client) -> None:
    await new_server(admin, "dup")
    r = await add_server(admin, "dup", url="https://otro.example")
    assert r.status_code == 409
    assert "name_taken" in r.text
    assert TOKEN not in r.text
    assert len((await admin.get(BASE)).json()) == 1


async def test_nombre_duplicado_en_mayusculas_no_es_valido(admin: Client) -> None:
    await new_server(admin, "dup")
    assert (await add_server(admin, "DUP")).status_code == 422


# ---------- URL ----------

BAD_URLS = [
    "",
    "ftp://remoto.example",
    "javascript:alert(1)",
    "file:///etc/passwd",
    "//remoto.example",
    "remoto.example",
    "https://",
    "https:///x",
    "https://user@remoto.example",
    "https://user:pw@remoto.example",
    "https://:pw@remoto.example",
    "https://remoto.example?x=1",
    "https://remoto.example/?",
    "https://remoto.example#frag",
    "https://remoto.example/a?b=c#d",
    "https://remoto.example/" + "a" * 2048,
    "https://" + "a" * 2050 + ".example",
    "https://remoto.example\n/x",
    "https://remo to.example",
    "gopher://remoto.example",
    "data:text/html,x",
]


@pytest.mark.parametrize("url", BAD_URLS, ids=lambda u: repr(u[:50]))
async def test_url_invalida_da_422(admin: Client, url: str) -> None:
    r = await add_server(admin, "u", url=url)
    assert r.status_code == 422, (url[:60], r.text[:200])
    assert TOKEN not in r.text
    assert (await admin.get(BASE)).json() == []


async def test_url_de_2048_exactos_se_acepta_y_2049_no(admin: Client) -> None:
    ok = "https://h.example/" + "a" * (2048 - len("https://h.example/"))
    assert len(ok) == 2048
    assert (await add_server(admin, "a", url=ok)).status_code == 201
    assert (await add_server(admin, "b", url=ok + "a")).status_code == 422


async def test_url_con_ruta_y_barra_final_se_guarda_sin_barra(admin: Client) -> None:
    r = await add_server(admin, "ruta", url="https://h.example/rastro/")
    assert r.status_code == 201
    assert r.json()["url"] == "https://h.example/rastro"


@pytest.mark.parametrize(
    "url", ["http://remoto.example:8090", "HTTPS://Remoto.Example", "https://bücher.example"]
)
async def test_urls_validas_y_idn_no_dan_500(admin: Client, url: str) -> None:
    r = await add_server(admin, "ok", url=url)
    assert r.status_code in (201, 422), r.text
    assert TOKEN not in r.text


# ---------- token ----------

BAD_TOKENS = [
    "",
    "x" * 15,
    "x" * 4097,
    "con espacio 123456789",
    "salto\nde linea 123456",
    "tab\t1234567890123456",
    "ñandú-ñandú-ñandú-ñandú",
    "emoji-\U0001f600-1234567890",
    "nul\x00-1234567890123456",
    " " * 20,
]


@pytest.mark.parametrize("token", BAD_TOKENS, ids=lambda t: repr(t[:25]))
async def test_token_invalido_da_422_y_no_se_devuelve(admin: Client, token: str) -> None:
    r = await add_server(admin, "t", token=token)
    assert r.status_code == 422
    if token.strip():
        assert token not in r.text
    assert (await admin.get(BASE)).json() == []


@pytest.mark.parametrize("token", ["x" * 16, "x" * 4096, "!~" * 20])
async def test_token_en_los_bordes_se_acepta(admin: Client, token: str) -> None:
    r = await add_server(admin, "t", token=token)
    assert r.status_code == 201
    assert token not in r.text


@pytest.mark.parametrize(
    "extra", [{"id": "x"}, {"enabled": True}, {"manifest": {}}, {"foo": 1}, {"has_token": True}]
)
async def test_campos_de_mas_dan_422(admin: Client, extra: dict[str, Any]) -> None:
    r = await add_server(admin, "e", **extra)
    assert r.status_code == 422
    assert TOKEN not in r.text


async def test_kind_desconocido_se_rechaza(admin: Client) -> None:
    # `trx` se admite desde F6 · E4 (test_trx_admin.py); el resto sigue rechazándose
    for kind in ("TRX", "", "otro", None):
        r = await add_server(admin, "k", kind=kind)
        assert r.status_code == 422, kind
        assert TOKEN not in r.text


async def test_422_no_devuelve_lo_enviado(admin: Client) -> None:
    r = await add_server(admin, "NOVALE", token="SECRETO-DE-422-" + "z" * 20, url="ftp://x")
    assert r.status_code == 422
    assert "SECRETO-DE-422" not in r.text


# ---------- PATCH / DELETE ----------


async def test_patch_con_reglas_iguales_y_sin_filtrar(
    admin: Client, audit_log: AuditReader
) -> None:
    sid = await new_server(admin)
    assert (await admin.patch(f"{BASE}/{sid}", json={"url": "ftp://x"})).status_code == 422
    assert (await admin.patch(f"{BASE}/{sid}", json={"token": "corto"})).status_code == 422
    assert (await admin.patch(f"{BASE}/{sid}", json={"name": "otro"})).status_code == 422
    new_tok = "NUEVO-TOKEN-ROTADO-0123456789"
    r = await admin.patch(f"{BASE}/{sid}", json={"token": new_tok, "enabled": False})
    assert r.status_code == 200
    assert new_tok not in r.text and TOKEN not in r.text
    assert r.json()["enabled"] is False
    ev = [e for e in await audit_log() if e["action"] == "remote_server.updated"]
    assert ev and all(new_tok not in json.dumps(e) and TOKEN not in json.dumps(e) for e in ev)
    assert any(e["details"].get("token_changed") is True for e in ev)


async def test_patch_y_delete_de_id_inexistente_o_basura(admin: Client) -> None:
    ghost = "00000000-0000-0000-0000-000000000000"
    assert (await admin.patch(f"{BASE}/{ghost}", json={"enabled": False})).status_code == 404
    assert (await admin.delete(f"{BASE}/{ghost}")).status_code == 404
    assert (await admin.post(f"{BASE}/{ghost}/manifest")).status_code == 404
    for junk in ("no-uuid", "1' OR '1'='1", "..%2f..", "%00"):
        r = await admin.delete(f"{BASE}/{junk}")
        assert r.status_code in (404, 422), junk


async def test_delete_borra_y_audita(admin: Client, audit_log: AuditReader) -> None:
    sid = await new_server(admin)
    assert (await admin.delete(f"{BASE}/{sid}")).status_code == 204
    assert (await admin.delete(f"{BASE}/{sid}")).status_code == 404
    actions = [e["action"] for e in await audit_log()]
    assert "remote_server.created" in actions and "remote_server.deleted" in actions


# ---------- el token no sale en ninguna parte ----------


async def audit_text(admin: Client, audit_log: AuditReader) -> str:
    return json.dumps(await audit_log())


async def test_token_no_sale_en_respuestas_auditoria_bd_ni_registros(
    admin: Client,
    audit_log: AuditReader,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    seen: list[str] = []
    r = await add_server(admin)
    seen.append(r.text)
    sid = r.json()["id"]
    seen.append((await admin.get(BASE)).text)
    seen.append((await admin.patch(f"{BASE}/{sid}", json={"enabled": True})).text)
    seen.append((await read_manifest(admin, sid)).text)
    with remote():
        seen.append((await admin.post(f"{BASE}/{sid}/test")).text)
    with remote(status=401):
        seen.append((await admin.post(f"{BASE}/{sid}/test")).text)
        seen.append((await admin.post(f"{BASE}/{sid}/manifest")).text)
    with remote(raw=b"x" * 50, status=500):
        seen.append((await admin.post(f"{BASE}/{sid}/manifest")).text)
    seen.append((await admin.get(BASE)).text)
    seen.append((await admin.get("/api/admin/transforms")).text)
    seen.append((await admin.get("/api/transforms")).text)
    for blob in seen:
        assert TOKEN not in blob
    assert TOKEN not in await audit_text(admin, audit_log)
    async with get_engine().begin() as conn:
        rows = (
            (await conn.execute(text("SELECT row_to_json(r)::text FROM remote_servers r")))
            .scalars()
            .all()
        )
    assert rows and all(TOKEN not in x for x in rows), "el token se guarda en claro"
    out, err = capfd.readouterr()
    assert TOKEN not in caplog.text + out + err


async def test_servidor_que_devuelve_el_token_en_su_cuerpo_no_lo_propaga(admin: Client) -> None:
    """Un cuerpo de error que repite el token del cliente no debe salir en la respuesta."""
    sid = await new_server(admin)
    for status, raw in [
        (500, TOKEN.encode()),
        (200, TOKEN.encode()),
        (403, json.dumps({"error": TOKEN}).encode()),
    ]:
        r = await read_manifest(admin, sid, raw=raw, status=status)
        assert r.status_code == 422
        assert TOKEN not in r.text
    assert TOKEN not in (await admin.get(BASE)).text


# ---------- manifest / test y SSRF ----------


@pytest.mark.parametrize(
    "host",
    ["10.0.0.5", "169.254.169.254", "192.168.1.10", "[::1]", "0.0.0.0"],  # noqa: S104
)
async def test_servidor_en_direccion_interna_se_bloquea(admin: Client, host: str) -> None:
    sid = await new_server(admin, "int", url=f"http://{host}:8090")
    r = await admin.post(f"{BASE}/{sid}/manifest")
    assert r.status_code == 422
    assert r.json()["detail"] == "manifest_rejected"
    t = await admin.post(f"{BASE}/{sid}/test")
    assert t.status_code == 200
    assert t.json()["ok"] is False and t.json()["status"] is None
    assert TOKEN not in r.text + t.text


async def test_probar_no_guarda_nada(admin: Client) -> None:
    sid = await new_server(admin)
    with remote(manifest(tdef("a"), tdef("b"))):
        t = await admin.post(f"{BASE}/{sid}/test")
    assert t.status_code == 200 and t.json()["ok"] is True and t.json()["transforms"] == 2
    s = (await admin.get(BASE)).json()[0]
    assert s["manifest"] is None and s["transforms"] == [] and s["manifest_read_at"] is None


async def test_probar_con_401_informa_sin_500(admin: Client) -> None:
    sid = await new_server(admin)
    with remote(status=401):
        t = await admin.post(f"{BASE}/{sid}/test")
    assert t.status_code == 200
    assert t.json()["ok"] is False and t.json()["status"] == 401
    assert "token" in t.json()["error"].lower()


async def test_auditoria_de_alta_trae_url_y_no_el_token(
    admin: Client, audit_log: AuditReader
) -> None:
    await new_server(admin)
    ev = [e for e in await audit_log() if e["action"] == "remote_server.created"]
    assert len(ev) == 1
    assert URL in json.dumps(ev[0]["details"])
    assert TOKEN not in json.dumps(ev[0])


async def test_nuevo_cliente_sin_sesion_no_ve_servidores() -> None:
    async with new_client() as c:
        assert (await c.get(BASE)).status_code == 401
