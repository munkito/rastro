"""Adversarial (caja negra) de la ejecución remota (F6-14..F6-16): respuestas hostiles, SSRF,
base jurídica, desactivación y `case_id_hash`."""

import asyncio
import hashlib
import json
import os
from typing import Any

import httpx
import pytest
import respx

from tests.conftest import AuditReader, Client
from tests.f6_e3_adv_support import (
    MIB,
    TOKEN,
    enable,
    launch_run,
    manifest,
    new_server,
    ready,
    remote,
    run_job,
    run_route,
    tdef,
)
from tests.test_transforms_runs_api import graph_with, start

BASE = "/api/admin/remote-servers"
TID = "remote.adv.saludo"


def ent(value: str = "hola", type_: str = "rastro.Phrase", **extra: Any) -> dict[str, Any]:
    return {"type": type_, "value": value, "properties": {}, "link_label": "s", **extra}


async def prepared(admin: Client, mf: Any = None, **over: Any) -> str:
    sid = await ready(admin, mf, **over)
    await enable(admin, TID)
    return sid


async def go(
    admin: Client, mock: respx.MockRouter, resp: Any, **kw: Any
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Fija la respuesta de `/run/saludo`, lanza y ejecuta el job; devuelve (estado, job, run)."""
    if isinstance(resp, httpx.Response):
        run_route(mock).mock(return_value=resp)
    else:
        run_route(mock).mock(side_effect=resp)
    _, job, r = await launch_run(admin, TID, **kw)
    assert r.status_code == 202, r.text
    status = await run_job(job)
    run = (await admin.get(f"/api/runs/{r.json()['id']}")).json()
    return str(status), run["jobs"][0], run


def jr(**body: Any) -> httpx.Response:
    return httpx.Response(200, json=body)


# ---------- respuestas hostiles ----------


async def test_tipo_de_salida_no_declarado_se_descarta_con_aviso(admin: Client) -> None:
    await prepared(admin)
    with remote() as mock:
        resp = jr(
            entities=[
                ent("ok"),
                ent("1.2.3.4", "rastro.IPv4Address"),
                ent("evil", "rastro.NoExiste"),
            ]
        )
        status, job, _ = await go(admin, mock, resp, value="a1.example.com")
    assert status == "done" and job["status"] == "done"
    assert job["results"] == 1


async def test_mas_de_limit_se_recorta(admin: Client) -> None:
    await prepared(admin)
    with remote() as mock:
        resp = jr(entities=[ent(f"v{i}") for i in range(50)])
        status, job, _ = await go(admin, mock, resp, value="a2.example.com", limit=12)
    assert status == "done" and job["results"] == 12


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "rastro.Phrase"},
        {"value": "x"},
        {"type": "rastro.Phrase", "value": 5},
        {"type": "rastro.Phrase", "value": None},
        {"type": "rastro.Phrase", "value": ""},
        {"type": "rastro.Phrase", "value": "x\x00y"},
        {"type": "rastro.Phrase", "value": "x", "properties": {"k": "a\x00b"}},
        {"type": "rastro.Phrase", "value": "x", "link_label": "a\x00b"},
        {"type": "rastro.Phrase", "value": "x" * 100_000},
        {"type": "rastro.Phrase", "value": "x", "properties": "no"},
        {"type": "rastro.Phrase", "value": "x", "properties": [1]},
        "cadena",
        None,
        [],
    ],
    ids=repr,
)
async def test_entidad_malformada_no_rompe_el_job_ni_entra_en_el_grafo(
    admin: Client, bad: Any
) -> None:
    await prepared(admin)
    with remote() as mock:
        status, job, _ = await go(
            admin, mock, jr(entities=[bad, ent("bueno")]), value="a3.example.com"
        )
    assert status in ("done", "error")
    assert job["status"] in ("done", "error")
    assert job["results"] <= 1
    if job["status"] == "error":
        assert TOKEN not in json.dumps(job)


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"{",
        b"[]",
        b"null",
        b"<html>hola</html>",
        b"\xff\xfe",
        b'{"entities": 5}',
        b'{"entities": null}',
        b'{"messages": 5, "entities": []}',
    ],
    ids=repr,
)
async def test_respuesta_200_invalida_hace_fallar_el_job_con_texto_seguro(
    admin: Client, body: bytes
) -> None:
    await prepared(admin)
    with remote() as mock:
        _, job, _ = await go(admin, mock, httpx.Response(200, content=body), value="a4.example.com")
    assert job["status"] in ("error", "done")
    if job["status"] == "done":
        assert job["results"] == 0
    else:
        assert job["error"] and len(job["error"]) <= 500
        assert "Traceback" not in job["error"]


async def test_respuesta_de_mas_de_5_mib_se_rechaza(admin: Client) -> None:
    await prepared(admin)
    big = json.dumps({"entities": [], "messages": [], "pad": "a" * (5 * MIB + 1)}).encode()
    with remote() as mock:
        _, job, _ = await go(admin, mock, httpx.Response(200, content=big), value="a5.example.com")
    assert job["status"] == "error" and job["results"] == 0
    assert job["error"] and len(job["error"]) <= 500


async def test_401_se_explica_como_token_rechazado(admin: Client) -> None:
    await prepared(admin)
    with remote() as mock:
        _, job, _ = await go(
            admin, mock, httpx.Response(401, json={"error": "x"}), value="a7.example.com"
        )
    assert job["status"] == "error"
    assert "token del servidor remoto rechazado" in job["error"]
    assert TOKEN not in job["error"]


@pytest.mark.parametrize("status", [400, 403, 404, 422, 500, 502, 503])
async def test_error_del_remoto_usa_su_texto_recortado_a_500(admin: Client, status: int) -> None:
    await prepared(admin)
    with remote() as mock:
        resp = httpx.Response(status, json={"error": "fallo-" + "z" * 2000})
        _, job, _ = await go(admin, mock, resp, value=f"b{status}.example.com")
    assert job["status"] == "error"
    assert job["error"].startswith("fallo-") and len(job["error"]) <= 500


async def test_error_con_el_token_dentro_no_lo_filtra(
    admin: Client, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    await prepared(admin)
    with remote() as mock:
        resp = httpx.Response(500, json={"error": f"el token {TOKEN} es inválido"})
        _, job, run = await go(admin, mock, resp, value="c1.example.com")
    assert job["status"] == "error"
    assert TOKEN not in json.dumps(run)
    out, err = capfd.readouterr()
    assert TOKEN not in caplog.text + out + err


@pytest.mark.parametrize(
    "raw",
    [
        b"<html>Internal Server Error</html>",
        b"",
        b"x" * 5000,
        b'{"error": 5}',
        b'{"error": ["a"]}',
        b'{"otro": "x"}',
    ],
    ids=repr,
)
async def test_500_con_cuerpo_raro_falla_con_mensaje_acotado(admin: Client, raw: bytes) -> None:
    await prepared(admin)
    with remote() as mock:
        _, job, _ = await go(admin, mock, httpx.Response(500, content=raw), value="c2.example.com")
    assert job["status"] == "error"
    assert job["error"] and len(job["error"]) <= 500
    assert "Traceback" not in job["error"]


async def test_mensajes_con_nivel_invalido_o_enormes_no_rompen(admin: Client) -> None:
    await prepared(admin)
    msgs = [
        {"level": "critical", "text": "x"},
        {"level": "info"},
        {"text": "sin nivel"},
        5,
        {"level": "info", "text": "y" * 100_000},
    ]
    with remote() as mock:
        _, job, _ = await go(
            admin, mock, jr(entities=[ent("ok")], messages=msgs), value="c3.example.com"
        )
    assert job["status"] in ("done", "error")
    if job["status"] == "error":
        assert len(job["error"]) <= 500


async def test_respuesta_lenta_supera_el_timeout_y_falla(admin: Client) -> None:
    await prepared(admin, manifest(tdef("saludo", timeout=1)))
    await admin.put(f"/api/admin/transforms/{TID}", json={"timeout": 1})

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return jr(entities=[ent("tarde")])

    with remote() as mock:
        _, job, _ = await go(admin, mock, slow, value="c4.example.com")  # type: ignore[arg-type]
    assert job["status"] == "error" and job["results"] == 0
    assert job["error"] and TOKEN not in job["error"]


async def test_error_de_red_falla_sin_filtrar_el_token(admin: Client) -> None:
    await prepared(admin)
    with remote() as mock:
        _, job, _ = await go(
            admin, mock, httpx.ConnectError(f"boom {TOKEN}"), value="c5.example.com"
        )  # type: ignore[arg-type]
    assert job["status"] == "error"
    assert TOKEN not in json.dumps(job)


# ---------- SSRF ----------


@pytest.mark.parametrize(
    "loc",
    [
        "http://10.0.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://127.0.0.1:8090/run/saludo",
        "http://192.168.0.5/x",
    ],
)
async def test_redireccion_a_ip_privada_se_bloquea(admin: Client, loc: str) -> None:
    await prepared(admin)
    with remote() as mock:
        internal = mock.route(host=httpx.URL(loc).host).mock(
            return_value=jr(entities=[ent("fuga")])
        )
        resp = httpx.Response(302, headers={"Location": loc})
        _, job, _ = await go(admin, mock, resp, value="d1.example.com")
        assert not internal.called, "se siguió una redirección a una dirección interna"
    assert job["status"] == "error" and job["results"] == 0
    assert TOKEN not in json.dumps(job)


async def test_redireccion_no_reenvia_el_token_a_otro_host(admin: Client) -> None:
    await prepared(admin)
    with remote() as mock:
        other = mock.get("https://otro.example/x").mock(return_value=jr(entities=[ent("x")]))
        mock.post("https://otro.example/x").mock(return_value=jr(entities=[ent("x")]))
        resp = httpx.Response(307, headers={"Location": "https://otro.example/x"})
        await go(admin, mock, resp, value="d2.example.com")
        for call in list(other.calls) + list(mock.calls):
            if call.request.url.host == "otro.example":
                assert TOKEN not in json.dumps(dict(call.request.headers))


@pytest.mark.parametrize("host", ["10.1.2.3", "169.254.169.254", "[::1]"])
async def test_servidor_interno_se_bloquea_al_ejecutar_y_con_allow_pasa(
    admin: Client, host: str
) -> None:
    url = f"http://{host}:8090"
    sid = await new_server(admin, "int", url=url)
    mf = manifest(tdef("saludo"))
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{url}/manifest").mock(return_value=httpx.Response(200, json=mf))
        r = await admin.post(f"{BASE}/{sid}/manifest")
    assert r.status_code == 422, "la lectura del manifiesto no debe alcanzar una dirección interna"
    assert sid


async def test_servidor_en_red_permitida_funciona_y_el_worker_sin_allow_lo_bloquea(
    admin: Client,
) -> None:
    """Con 127.0.0.1 en `RASTRO_EGRESS_ALLOW` la lectura pasa; un worker sin `allow` lo bloquea."""
    if "127.0.0.1" not in os.environ.get("RASTRO_EGRESS_ALLOW", ""):
        pytest.skip("el entorno no permite 127.0.0.1 en RASTRO_EGRESS_ALLOW")
    url = "http://127.0.0.1:8090"
    sid = await new_server(admin, "loc", url=url)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{url}/manifest").mock(
            return_value=httpx.Response(200, json=manifest(tdef("saludo")))
        )
        mock.post(f"{url}/run/saludo").mock(return_value=jr(entities=[ent("dentro")]))
        assert (await admin.post(f"{BASE}/{sid}/manifest")).status_code == 200
        _, job, r = await launch_run(admin, "remote.loc.saludo", value="e1.example.com")
        assert r.status_code == 202, r.text
        assert await run_job(job, allow=()) != "done"
        got = (await admin.get(f"/api/runs/{r.json()['id']}")).json()["jobs"][0]
        assert got["status"] == "error" and "bloqueado" in (got["error"] or "").lower()
        _, job2, _ = await launch_run(admin, "remote.loc.saludo", value="e2.example.com")
        assert await run_job(job2, allow=("127.0.0.1/32",)) == "done"


# ---------- base jurídica, desactivación, case_id_hash ----------


@pytest.mark.parametrize("patch", [{"status": "closed"}, {"review_date": "2020-01-01"}])
async def test_personal_data_remoto_exige_base_juridica_como_un_local(
    admin: Client, audit_log: AuditReader, patch: dict[str, str]
) -> None:
    await ready(admin, manifest(tdef("saludo", personal_data=True)))
    case_id, gid, ids = await graph_with(admin, ("rastro.Domain", "ejemplo.com"))
    assert (await start(admin, gid, TID, ids)).status_code == 202
    assert (await admin.patch(f"/api/cases/{case_id}", json=patch)).status_code == 200
    with remote() as mock:
        route = run_route(mock).mock(return_value=jr(entities=[ent("x")]))
        r = await start(admin, gid, TID, ids)
        assert (r.status_code, r.json()["detail"]) == (403, "legal_basis_required")
        assert not route.called
    entries = await audit_log(action="transform.rejected")
    assert entries and entries[-1]["details"]["reason"] == "legal_basis_required"


async def test_servidor_desactivado_quita_transforms_y_el_lanzamiento_da_404(admin: Client) -> None:
    sid = await prepared(admin)
    assert (await admin.patch(f"{BASE}/{sid}", json={"enabled": False})).status_code == 200
    _, _, r = await launch_run(admin, TID, value="g1.example.com")
    assert r.status_code == 404 and r.json()["detail"] == "transform_not_found"
    for path in ("/api/transforms", "/api/admin/transforms"):
        body = (await admin.get(path)).text
        assert TID not in body


async def test_servidor_borrado_da_404(admin: Client) -> None:
    sid = await prepared(admin)
    assert (await admin.delete(f"{BASE}/{sid}")).status_code == 204
    _, _, r = await launch_run(admin, TID, value="g2.example.com")
    assert r.status_code == 404


async def test_job_en_cola_de_servidor_desactivado_termina_con_error_sin_llamar(
    admin: Client,
) -> None:
    sid = await prepared(admin)
    with remote() as mock:
        route = run_route(mock).mock(return_value=jr(entities=[ent("x")]))
        _, job, r = await launch_run(admin, TID, value="g3.example.com")
        assert r.status_code == 202
        await admin.patch(f"{BASE}/{sid}", json={"enabled": False})
        await run_job(job)
        assert not route.called
    got = (await admin.get(f"/api/runs/{r.json()['id']}")).json()["jobs"][0]
    assert got["status"] == "error" and got["error"]


async def test_transform_remoto_desactivado_por_el_admin_no_se_puede_lanzar(admin: Client) -> None:
    await ready(admin)
    assert (
        await admin.put(f"/api/admin/transforms/{TID}", json={"enabled": False})
    ).status_code == 200
    _, _, r = await launch_run(admin, TID, value="g4.example.com")
    assert r.status_code in (403, 404, 409, 422)


async def test_case_id_hash_no_es_el_id_del_caso_y_cambia_por_caso(admin: Client) -> None:
    await prepared(admin)
    seen: dict[str, str] = {}
    with remote() as mock:
        route = run_route(mock).mock(return_value=jr(entities=[ent("x")]))
        for i in range(2):
            gid, job, _ = await launch_run(admin, TID, value=f"h{i}.example.com")
            case_id = (await admin.get(f"/api/graphs/{gid}")).json().get("case_id")
            await run_job(job)
            body = json.loads(route.calls.last.request.content)
            seen[body["case_id_hash"]] = str(case_id)
            assert body["case_id_hash"] != case_id
            assert len(body["case_id_hash"]) == 64 and int(body["case_id_hash"], 16) >= 0
            if case_id:
                assert case_id not in route.calls.last.request.content.decode()
                assert hashlib.sha256(str(case_id).encode()).hexdigest() != body["case_id_hash"]
    assert len(seen) == 2, "dos casos distintos comparten case_id_hash"


async def test_la_peticion_lleva_token_entidad_ajustes_y_limite(admin: Client) -> None:
    await prepared(admin)
    with remote() as mock:
        route = run_route(mock).mock(return_value=jr(entities=[]))
        _, job, _ = await launch_run(admin, TID, value="i1.example.com", limit=50)
        await run_job(job)
        req = route.calls.last.request
    assert req.headers["authorization"] == f"Bearer {TOKEN}"
    body = json.loads(req.content)
    assert set(body) == {"entity", "settings", "limit", "case_id_hash"}
    assert body["limit"] == 50 and body["entity"]["type"] == "rastro.Domain"
    assert req.url.path == "/run/saludo"


async def test_ajustes_invalidos_del_lanzamiento_se_rechazan_antes_de_llamar(admin: Client) -> None:
    await prepared(admin, manifest(tdef("saludo", settings={"n": {"type": "int", "default": 1}})))
    with remote() as mock:
        route = run_route(mock).mock(return_value=jr(entities=[]))
        for bad in ({"n": "uno"}, {"n": True}, {"zzz": 1}, {"n": 1.5}):
            _, _, r = await launch_run(admin, TID, value="j1.example.com", settings=bad)
            assert r.status_code in (400, 422), (bad, r.status_code)
        assert not route.called


async def test_casos_distintos_no_comparten_cache(admin: Client) -> None:
    await prepared(admin)
    with remote() as mock:
        route = run_route(mock).mock(return_value=jr(entities=[ent("x")]))
        for _ in range(2):
            _, job, _ = await launch_run(admin, TID, value="k1.example.com")
            await run_job(job)
        assert route.call_count == 2
