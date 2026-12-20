"""Adversarial (caja negra) de la administración TRX (F6-17): alta, roles, CSRF y lista de
transforms (todo o nada)."""

import json
from typing import Any

import httpx
import pytest

from tests.conftest import AuditReader, Client, MakeClient
from tests.f6_e3_adv_support import launch_run, new_server
from tests.f6_e4_adv_support import (
    BASE,
    TID,
    TOKEN,
    URL,
    add_trx,
    doc,
    ent,
    listed_ids,
    new_trx,
    put_transforms,
    tdef,
    trx_ready,
    trx_remote,
    xml_resp,
)

# ---------- alta ----------


async def test_alta_trx_sin_token_es_valida_y_marca_has_token_false(admin: Client) -> None:
    r = await add_trx(admin, token=...)
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "trx" and r.json()["has_token"] is False
    assert "token" not in r.json()


async def test_alta_trx_con_token_lo_oculta(admin: Client) -> None:
    r = await add_trx(admin)
    assert r.status_code == 201 and r.json()["has_token"] is True
    assert TOKEN not in r.text and TOKEN not in (await admin.get(BASE)).text


@pytest.mark.parametrize("kind", ["rastro", None])
async def test_alta_rastro_sin_token_se_rechaza(admin: Client, kind: str | None) -> None:
    body: dict[str, Any] = {"name": "sintok", "url": URL}
    if kind:
        body["kind"] = kind
    r = await admin.post(BASE, json=body)
    assert r.status_code == 422
    assert (await admin.get(BASE)).json() == []


@pytest.mark.parametrize(
    "token",
    ["corto", "x" * 15, "con espacio 0123456789", "salto\nde0123456789ab", "ñ" * 20, "x" * 4097],
)
async def test_alta_trx_con_token_presente_pero_invalido_se_rechaza(
    admin: Client, token: str
) -> None:
    r = await add_trx(admin, token=token)
    assert r.status_code == 422, r.text
    assert (await admin.get(BASE)).json() == []


@pytest.mark.parametrize("token", [None, ""])
async def test_alta_trx_con_token_nulo_o_vacio_no_da_500(admin: Client, token: Any) -> None:
    r = await add_trx(admin, token=token)
    assert r.status_code in (201, 422), r.text
    if r.status_code == 201:
        assert r.json()["has_token"] is False


@pytest.mark.parametrize("kind", ["TRX", "Trx", "maltego", "trx ", "", None, 5, ["trx"]])
async def test_kind_invalido_da_422(admin: Client, kind: Any) -> None:
    r = await admin.post(BASE, json={"name": "k", "kind": kind, "url": URL, "token": TOKEN})
    assert r.status_code == 422, r.text
    assert (await admin.get(BASE)).json() == []


async def test_alta_trx_aplica_las_reglas_de_url_y_nombre(admin: Client) -> None:
    for url in (
        "ftp://x.example",
        "https://u:p@x.example",
        "https://x.example?a=1",
        "https://x.example#f",
    ):
        assert (await add_trx(admin, url=url)).status_code == 422, url
    assert (await add_trx(admin, name="Mal-Nombre")).status_code == 422
    assert (await add_trx(admin, "dup")).status_code == 201
    r = await add_trx(admin, "dup")
    assert r.status_code == 409 and "name_taken" in r.text


async def test_alta_audita_kind_y_url_sin_token(admin: Client, audit_log: AuditReader) -> None:
    await new_trx(admin)
    ev = [e for e in await audit_log() if e["action"] == "remote_server.created"]
    assert ev and "trx" in json.dumps(ev[-1]) and TOKEN not in json.dumps(ev)


# ---------- roles, sesión, CSRF ----------


@pytest.mark.parametrize("role", ["analyst", "viewer", "auditor"])
async def test_otros_roles_no_pueden_tocar_la_lista_ni_probar(
    make_user: MakeClient, admin: Client, role: str
) -> None:
    sid = await trx_ready(admin)
    c = await make_user(f"u_{role}", role)
    for method, url, body in [
        ("put", f"{BASE}/{sid}/transforms", {"transforms": []}),
        ("post", f"{BASE}/{sid}/manifest", None),
        ("post", f"{BASE}/{sid}/test", None),
    ]:
        r = await c.request(method, url, json=body)
        assert r.status_code == 403, (role, method, r.text)
    assert TID in await listed_ids(admin)


async def test_sin_sesion_las_rutas_trx_dan_401(anon: Client, admin: Client) -> None:
    sid = await trx_ready(admin)
    for method, url in [
        ("put", f"{BASE}/{sid}/transforms"),
        ("post", f"{BASE}/{sid}/manifest"),
        ("post", f"{BASE}/{sid}/test"),
    ]:
        assert (await anon.request(method, url, json={})).status_code == 401, url


async def test_sin_csrf_el_put_de_transforms_da_403_y_no_cambia_nada(admin: Client) -> None:
    sid = await trx_ready(admin)
    async with httpx.AsyncClient(
        transport=admin._transport, base_url="https://test", cookies=admin.cookies
    ) as c:
        r = await c.put(f"{BASE}/{sid}/transforms", json={"transforms": []})
    assert r.status_code == 403
    assert TID in await listed_ids(admin)


# ---------- PUT transforms: todo o nada ----------

BAD_TRX_NAMES = [
    "a b", "../x", "a/b", "a%2Fb", "%2F", "..%2F..", "", "x" * 129, "ñandú", "a\nb", "a?b", "a#b",
    "a\\b", "a:b", "a\x00b", " a", "a ", "a;b", "http://x", "<x>", "a@b", "\u2028",
]  # fmt: skip


@pytest.mark.parametrize("name", BAD_TRX_NAMES, ids=lambda n: repr(n[:20]))
async def test_trx_name_invalido_rechaza_la_lista_entera_y_conserva_la_anterior(
    admin: Client, name: str
) -> None:
    sid = await trx_ready(admin, [tdef("viejo", trx_name="Viejo")])
    r = await put_transforms(admin, sid, [tdef("nuevo_ok"), tdef("malo", trx_name=name)])
    assert r.status_code == 422, (name, r.text)
    assert r.json()["detail"] == "transforms_invalid" and isinstance(r.json()["info"], list)
    assert any("malo" in line for line in r.json()["info"])
    assert await listed_ids(admin) == {"remote.trx.viejo"}


@pytest.mark.parametrize("name", ["x", "x" * 128, "a.b-c_d", "A9", "..", ".", "-", "_"])
async def test_trx_name_en_los_bordes_validos_se_acepta_o_se_neutraliza(
    admin: Client, name: str
) -> None:
    sid = await new_trx(admin)
    r = await put_transforms(admin, sid, [tdef("t", trx_name=name)])
    if name in ("..", "."):
        # cumple la regex documentada: o se rechaza, o la petición real no puede salir de /run/
        if r.status_code == 200:
            await admin.put("/api/admin/transforms/remote.trx.t", json={"enabled": True})
            with trx_remote() as mock:
                mock.route(host="remoto.example").mock(return_value=xml_resp(doc(ent("x"))))
                _, job, _ = await launch_run(admin, "remote.trx.t", value="n1.example.com")
                from tests.f6_e3_adv_support import run_job

                await run_job(job)
                for call in mock.calls:
                    assert call.request.url.path.startswith("/run/"), call.request.url
        else:
            assert r.status_code == 422
    else:
        assert r.status_code == 200, r.text


async def test_ids_duplicados_rechazan_la_lista(admin: Client) -> None:
    sid = await new_trx(admin)
    r = await put_transforms(admin, sid, [tdef("a"), tdef("a", trx_name="Otro")])
    assert r.status_code == 422 and r.json()["detail"] == "transforms_invalid"
    assert await listed_ids(admin) == set()


@pytest.mark.parametrize(
    "bad",
    [
        {"active": ...},
        {"personal_data": ...},
        {"active": "yes"},
        {"active": 1},
        {"active": None},
        {"personal_data": "false"},
        {"trx_name": ...},
        {"trx_name": 5},
        {"trx_name": None},
        {"trx_name": ["a"]},
        {"id": "Mayus"},
        {"id": "con-guion"},
        {"id": "x" * 65},
        {"id": ""},
        {"id": 5},
        {"input": ["rastro.NoExiste"]},
        {"input": []},
        {"input": "rastro.Domain"},
        {"outputs": ["rastro.NoExiste"]},
        {"outputs": []},
        {"outputs": ["rastro.Phrase", "otra.Cosa"]},
        {"timeout": 0},
        {"timeout": 61},
        {"timeout": -1},
        {"timeout": "30"},
        {"version": "abc"},
        {"version": "1.0"},
        {"settings": {"x": {"type": "raro", "default": 1}}},
        {"settings": {"x": {"type": "integer", "default": "no"}}},
        {"settings": {"x": {"type": "bool", "default": False, "admin_only": True}}},
        {"settings": "no"},
        {"display_name": 5},
    ],
    ids=lambda d: json.dumps(d, default=str)[:50],
)
async def test_un_transform_mal_declarado_rechaza_todo_y_conserva_lo_anterior(
    admin: Client, bad: dict[str, Any]
) -> None:
    sid = await trx_ready(admin, [tdef("viejo", trx_name="Viejo")])
    item = tdef("malo")
    for k, v in bad.items():
        if v is ...:
            item.pop(k, None)
        else:
            item[k] = v
    r = await put_transforms(admin, sid, [tdef("bueno"), item])
    assert r.status_code == 422, (bad, r.text)
    assert r.json()["detail"] == "transforms_invalid"
    assert await listed_ids(admin) == {"remote.trx.viejo"}


@pytest.mark.parametrize(
    "body",
    [
        {"transforms": {}},
        {"transforms": "x"},
        {"transforms": None},
        {},
        {"transforms": [], "otro": 1},
        {"transforms": [5]},
        {"transforms": [None]},
        {"transforms": ["x"]},
        {"transforms": [[]]},
    ],
    ids=repr,
)
async def test_cuerpo_de_la_lista_invalido_da_422(admin: Client, body: Any) -> None:
    sid = await trx_ready(admin)
    r = await admin.put(f"{BASE}/{sid}/transforms", json=body)
    assert r.status_code == 422, r.text
    assert TID in await listed_ids(admin)


async def test_cuerpo_no_json_o_nulo_da_422_no_500(admin: Client) -> None:
    sid = await trx_ready(admin)
    for content in (b"", b"{", b"null", b"[]", b'"x"'):
        r = await admin.put(
            f"{BASE}/{sid}/transforms",
            content=content,
            headers={"content-type": "application/json"},
        )
        assert r.status_code == 422, (content, r.status_code)


async def test_200_transforms_se_aceptan_y_201_no(admin: Client) -> None:
    sid = await new_trx(admin)
    many = [tdef(f"t{i}", trx_name=f"T{i}") for i in range(200)]
    assert (await put_transforms(admin, sid, many)).status_code == 200
    assert len(await listed_ids(admin)) == 200
    r = await put_transforms(admin, sid, [*many, tdef("t200", trx_name="T200")])
    assert r.status_code == 422
    assert len(await listed_ids(admin)) == 200


async def test_lista_vacia_deja_el_servidor_sin_transforms(admin: Client) -> None:
    sid = await trx_ready(admin)
    r = await put_transforms(admin, sid, [])
    assert r.status_code == 200
    assert await listed_ids(admin) == set()
    _, _, rr = await launch_run(admin, TID, value="e1.example.com")
    assert rr.status_code == 404


async def test_la_lista_nueva_sustituye_a_la_anterior(admin: Client) -> None:
    sid = await trx_ready(admin, [tdef("a"), tdef("b", trx_name="B")])
    assert (await put_transforms(admin, sid, [tdef("c", trx_name="C")])).status_code == 200
    assert await listed_ids(admin) == {"remote.trx.c"}


async def test_put_ok_limpia_manifest_error_y_audita_los_ids(
    admin: Client, audit_log: AuditReader
) -> None:
    sid = await new_trx(admin)
    r = await put_transforms(admin, sid, [tdef("a"), tdef("b", trx_name="B")])
    assert r.status_code == 200
    assert r.json()["manifest_error"] is None and r.json()["manifest_read_at"]
    assert TOKEN not in r.text
    ev = [e for e in await audit_log() if e["action"] == "remote_server.transforms_set"]
    assert ev and "a" in json.dumps(ev[-1]) and TOKEN not in json.dumps(ev)


async def test_put_rechazado_no_audita_transforms_set(
    admin: Client, audit_log: AuditReader
) -> None:
    sid = await new_trx(admin)
    await put_transforms(admin, sid, [tdef("a", trx_name="../x")])
    assert not [e for e in await audit_log() if e["action"] == "remote_server.transforms_set"]


async def test_put_en_servidor_rastro_da_409_y_en_id_inexistente_404(admin: Client) -> None:
    sid = await new_server(admin, "ras")
    r = await put_transforms(admin, sid, [tdef("a")])
    assert r.status_code == 409 and r.json()["detail"] == "not_trx"
    for bad in ("00000000-0000-0000-0000-000000000000", "no-es-uuid", "1"):
        r = await put_transforms(admin, bad, [])
        assert r.status_code in (404, 422), (bad, r.status_code)
