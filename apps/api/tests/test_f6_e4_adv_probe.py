"""Adversarial (caja negra) de /manifest, /test, base jurídica y desactivación de TRX (F6-17)."""

import json

import httpx
import pytest
import respx

from tests.conftest import AuditReader, Client
from tests.f6_e3_adv_support import add_server, launch_run, new_server
from tests.f6_e4_adv_support import (
    BASE,
    SRV,
    TID,
    TOKEN,
    URL,
    add_trx,
    doc,
    ent,
    go,
    listed_ids,
    new_trx,
    put_transforms,
    run_route,
    tdef,
    trx_ready,
    trx_remote,
    xml_resp,
)
from tests.graph_api_helpers import state
from tests.test_transforms_runs_api import graph_with, start

# ---------- /manifest y /test ----------


async def test_manifest_en_trx_da_409_sin_hacer_ninguna_peticion(admin: Client) -> None:
    sid = await trx_ready(admin)
    with respx.mock(assert_all_called=False) as mock:
        anything = mock.route().mock(return_value=httpx.Response(200, json={}))
        r = await admin.post(f"{BASE}/{sid}/manifest")
        assert not anything.called
    assert r.status_code == 409 and r.json()["detail"] == "trx_no_manifest" and r.json()["info"]
    assert TID in await listed_ids(admin)


async def test_probar_hace_solo_un_get_a_la_url_base_con_token(admin: Client) -> None:
    sid = await trx_ready(admin)
    with respx.mock(assert_all_called=False) as mock:
        get = mock.get(URL).mock(return_value=httpx.Response(200, text="ok"))
        other = mock.route().mock(return_value=httpx.Response(200))
        r = await admin.post(f"{BASE}/{sid}/test")
        assert get.call_count == 1
        assert get.calls.last.request.headers.get("authorization") == f"Bearer {TOKEN}"
        assert not [
            c for c in other.calls if c.request.method != "GET" or c.request.url.path != "/"
        ]
    assert r.status_code == 200
    b = r.json()
    assert b["ok"] is True and b["status"] == 200 and b["error"] is None and b["transforms"] == 1
    assert TOKEN not in r.text


@pytest.mark.parametrize("status", [200, 301, 404, 405, 418, 499])
async def test_probar_alcanzable_con_cualquier_codigo_menor_de_500(
    admin: Client, status: int
) -> None:
    sid = await trx_ready(admin)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(URL).mock(return_value=httpx.Response(status, text="x"))
        r = await admin.post(f"{BASE}/{sid}/test")
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["status"] == status


@pytest.mark.parametrize("status", [500, 502, 503, 599])
async def test_probar_no_alcanzable_con_5xx(admin: Client, status: int) -> None:
    sid = await trx_ready(admin)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(URL).mock(return_value=httpx.Response(status, text=TOKEN))
        r = await admin.post(f"{BASE}/{sid}/test")
    assert r.status_code == 200 and r.json()["ok"] is False
    assert TOKEN not in r.text


@pytest.mark.parametrize("status", [401, 403])
async def test_probar_con_401_o_403_dice_token_rechazado(admin: Client, status: int) -> None:
    sid = await trx_ready(admin)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(URL).mock(return_value=httpx.Response(status, text="no"))
        r = await admin.post(f"{BASE}/{sid}/test")
    assert r.status_code == 200 and r.json()["ok"] is False
    assert "token del servidor remoto rechazado" in r.json()["error"]


async def test_probar_sin_token_no_manda_authorization(admin: Client) -> None:
    sid = await trx_ready(admin, token=...)
    with respx.mock(assert_all_called=False) as mock:
        get = mock.get(URL).mock(return_value=httpx.Response(200, text="ok"))
        r = await admin.post(f"{BASE}/{sid}/test")
        assert "authorization" not in {k.lower() for k in get.calls.last.request.headers}
    assert r.json()["ok"] is True


@pytest.mark.parametrize("host", ["10.1.2.3", "169.254.169.254", "[::1]", "192.168.1.1"])
async def test_probar_destino_privado_se_bloquea_con_status_null(admin: Client, host: str) -> None:
    sid = await new_trx(admin, url=f"http://{host}:8091")
    with respx.mock(assert_all_called=False) as mock:
        spy = mock.route().mock(return_value=httpx.Response(200, text="dentro"))
        r = await admin.post(f"{BASE}/{sid}/test")
        assert not spy.called
    assert r.status_code == 200 and r.json()["ok"] is False and r.json()["status"] is None


async def test_probar_redireccion_a_ip_privada_no_se_sigue(admin: Client) -> None:
    sid = await trx_ready(admin)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(URL).mock(
            return_value=httpx.Response(302, headers={"Location": "http://10.0.0.1/"})
        )
        spy = mock.route(host="10.0.0.1").mock(return_value=httpx.Response(200))
        r = await admin.post(f"{BASE}/{sid}/test")
        assert not spy.called
    assert r.status_code == 200 and TOKEN not in r.text


async def test_probar_error_de_red_y_cuerpo_enorme_no_dan_500(admin: Client) -> None:
    sid = await trx_ready(admin)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(URL).mock(side_effect=httpx.ConnectError(f"boom {TOKEN}"))
        r = await admin.post(f"{BASE}/{sid}/test")
    assert r.status_code == 200 and r.json()["ok"] is False and TOKEN not in r.text
    with respx.mock(assert_all_called=False) as mock:
        mock.get(URL).mock(return_value=httpx.Response(200, content=b"A" * (10 * 1024 * 1024)))
        r = await admin.post(f"{BASE}/{sid}/test")
    assert r.status_code == 200


async def test_probar_cuenta_los_transforms_de_la_lista_guardada(admin: Client) -> None:
    sid = await trx_ready(admin, [tdef("a"), tdef("b", trx_name="B"), tdef("c", trx_name="C")])
    with respx.mock(assert_all_called=False) as mock:
        mock.get(URL).mock(return_value=httpx.Response(200, text="ok"))
        assert (await admin.post(f"{BASE}/{sid}/test")).json()["transforms"] == 3
        await put_transforms(admin, sid, [])
        assert (await admin.post(f"{BASE}/{sid}/test")).json()["transforms"] == 0


# ---------- base jurídica, desactivación ----------


@pytest.mark.parametrize("patch", [{"status": "closed"}, {"review_date": "2020-01-01"}])
async def test_trx_con_datos_personales_exige_base_juridica(
    admin: Client, patch: dict[str, str]
) -> None:
    await trx_ready(admin, [tdef(personal_data=True)])
    case_id, gid, ids = await graph_with(admin, ("rastro.Domain", "ejemplo.com"))
    assert (await start(admin, gid, TID, ids)).status_code == 202
    assert (await admin.patch(f"/api/cases/{case_id}", json=patch)).status_code == 200
    with trx_remote() as mock:
        route = run_route(mock).mock(return_value=xml_resp(doc(ent("x"))))
        r = await start(admin, gid, TID, ids)
        assert (r.status_code, r.json()["detail"]) == (403, "legal_basis_required")
        assert not route.called


async def test_servidor_trx_desactivado_quita_transforms_y_rechaza_lanzamientos(
    admin: Client,
) -> None:
    sid = await trx_ready(admin)
    assert (await admin.patch(f"{BASE}/{sid}", json={"enabled": False})).status_code == 200
    assert TID not in await listed_ids(admin)
    assert TID not in (await admin.get("/api/transforms")).text
    _, _, r = await launch_run(admin, TID, value="d1.example.com")
    assert r.status_code == 404 and r.json()["detail"] == "transform_not_found"
    assert (await admin.patch(f"{BASE}/{sid}", json={"enabled": True})).status_code == 200
    assert TID in await listed_ids(admin)


async def test_servidor_trx_borrado_da_404_y_su_id_se_puede_reusar(admin: Client) -> None:
    sid = await trx_ready(admin)
    assert (await admin.delete(f"{BASE}/{sid}")).status_code == 204
    _, _, r = await launch_run(admin, TID, value="d2.example.com")
    assert r.status_code == 404
    assert (await add_trx(admin)).status_code == 201


async def test_cambiar_el_token_o_la_url_conserva_la_lista(admin: Client) -> None:
    sid = await trx_ready(admin)
    r = await admin.patch(f"{BASE}/{sid}", json={"token": "nuevo-token-0123456789abcdef"})
    assert r.status_code == 200 and "nuevo-token" not in r.text
    assert TID in await listed_ids(admin)
    assert (await admin.patch(f"{BASE}/{sid}", json={"url": "ftp://x.example"})).status_code == 422
    assert TID in await listed_ids(admin)


async def test_transform_trx_activo_pasa_por_la_ejecucion_y_el_token_no_sale_en_ningun_sitio(
    admin: Client, audit_log: AuditReader
) -> None:
    await trx_ready(admin)
    with trx_remote() as mock:
        _, job, run = await go(admin, mock, xml_resp(doc(ent("ok"))), value="d3.example.com")
    assert job["status"] == "done"
    texts = [json.dumps(run), json.dumps(await audit_log()), (await admin.get(BASE)).text]
    assert all(TOKEN not in t for t in texts)
    _ = state


async def test_alta_de_servidor_rastro_y_trx_con_mismo_nombre_no_conviven(admin: Client) -> None:
    await new_server(admin, SRV)
    r = await add_trx(admin, SRV)
    assert r.status_code == 409
    assert (await add_server(admin, "otro")).status_code == 201
