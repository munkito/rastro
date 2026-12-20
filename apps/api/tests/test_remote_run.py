"""Transforms remotos de punta a punta (F6 · E3): lista, lanzamiento y job del worker.

El servidor remoto lo simula respx; el job corre con `run_transform`, como en el worker.
"""

import json
from typing import Any

import httpx
import pytest
import respx

from rastro_api.core.transforms.remote import UNDECRYPTABLE
from rastro_api.core.transforms.remote_run import case_id_hash
from rastro_api.main import app
from rastro_api.routers import admin_remote
from rastro_api.routers.common import master_key
from rastro_worker.execute import run_transform
from tests.conftest import Client
from tests.graph_api_helpers import state
from tests.remote_fixtures import TOKEN, URL, server_with_manifest
from tests.test_transforms_runs_api import graph_with, start
from tests.test_worker_execute import collect

SALUDO_ID = "remote.ejemplo.dominio_a_saludo"
CORREOS_ID = "remote.ejemplo.dominio_a_correos"
RUN_URL = f"{URL}/run/dominio_a_saludo"
BIG = b"x" * (5 * 1024 * 1024 + 1)


def ctx(allow: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "redis": app.state.redis,
        "registry": app.state.transforms,
        "catalog": app.state.catalog,
        "master": master_key(),
        "allow": allow,
    }


def phrase(value: str, **kw: Any) -> dict[str, Any]:
    return {"type": "rastro.Phrase", "value": value, "properties": {}, "link_label": "saludo", **kw}


async def launch(admin: Client, tid: str = SALUDO_ID, **kw: Any) -> tuple[str, str, dict[str, Any]]:
    case_id, gid, ids = await graph_with(admin, ("rastro.Domain", "example.com"))
    r = await start(admin, gid, tid, ids, **kw)
    assert r.status_code == 202, r.text
    return case_id, gid, r.json()


async def job_of(admin: Client, run: dict[str, Any]) -> dict[str, Any]:
    job: dict[str, Any] = (await admin.get(f"/api/runs/{run['id']}")).json()["jobs"][0]
    return job


async def test_listas_marcan_los_remotos(admin: Client) -> None:
    await server_with_manifest(admin)
    got = {t["id"]: t for t in (await admin.get("/api/transforms?type=rastro.Domain")).json()}
    remote = got[SALUDO_ID]
    assert remote["remote"] is True and remote["server"] == "ejemplo"
    assert remote["source"] == "Remoto: ejemplo" and remote["set"] == "remote.ejemplo"
    assert remote["settings"] == {"prefijo": {"type": "string", "default": "Hola"}}
    assert remote["applies_to"] == ["rastro.Domain"] and remote["active"] is False
    assert got[CORREOS_ID]["personal_data"] is True and got[CORREOS_ID]["active"] is True
    local = next(t for t in got.values() if not t["id"].startswith("remote."))
    assert local["remote"] is False and local["server"] is None
    admin_list = {
        t["id"]: t for t in (await admin.get("/api/admin/transforms")).json()["transforms"]
    }
    assert admin_list[SALUDO_ID]["remote"] is True and admin_list[SALUDO_ID]["enabled"] is True
    assert admin_list[SALUDO_ID]["default_cache_ttl"] == 3600
    r = await admin.put(f"/api/admin/transforms/{SALUDO_ID}", json={"enabled": False})
    assert r.status_code == 200, r.text
    got = {t["id"] for t in (await admin.get("/api/transforms")).json()}
    assert SALUDO_ID not in got and CORREOS_ID in got


async def test_ejecucion_de_punta_a_punta(admin: Client) -> None:
    await server_with_manifest(admin)
    case_id, gid, run = await launch(admin, settings={"prefijo": "Buenas"})
    drain, events = await collect(run["id"])
    reply = {
        "entities": [phrase("Buenas example.com")],
        "messages": [{"level": "info", "text": "1 resultado"}],
    }
    with respx.mock() as mock:
        route = mock.post(RUN_URL).mock(return_value=httpx.Response(200, json=reply))
        assert await run_transform(ctx(), run["jobs"][0]["id"]) == "done"
    await drain()
    request = route.calls[0].request
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    sent = json.loads(request.content)
    assert sent["entity"]["type"] == "rastro.Domain" and sent["entity"]["value"] == "example.com"
    assert isinstance(sent["entity"]["properties"], dict)
    assert sent["settings"] == {"prefijo": "Buenas"} and sent["limit"] == 12
    assert sent["case_id_hash"] == case_id_hash(master_key(), case_id) != case_id
    st = await state(admin, gid)
    [ph] = [e for e in st["entities"] if e["type_id"] == "rastro.Phrase"]
    assert ph["value"] == "Buenas example.com"
    assert st["links"][0]["label"] == "saludo"
    prov = ph["provenance"][0]
    assert prov["transform_id"] == SALUDO_ID and prov["source_name"] == "Remoto: ejemplo"
    assert prov["source_url"] == RUN_URL and len(prov["raw_response_sha256"]) == 64
    logs = [e["message"] for e in events if e["type"] == "log"]
    assert "1 resultado" in logs
    assert TOKEN not in json.dumps(events) + json.dumps(st)


async def test_case_id_hash_estable_en_el_mismo_caso(admin: Client) -> None:
    await server_with_manifest(admin)
    case_id, gid, run = await launch(admin)
    st = await state(admin, gid)
    eid = st["entities"][0]["id"]
    run2 = (await start(admin, gid, SALUDO_ID, [eid], settings={"prefijo": "Otro"})).json()
    with respx.mock() as mock:
        route = mock.post(RUN_URL).mock(return_value=httpx.Response(200, json={"entities": []}))
        await run_transform(ctx(), run["jobs"][0]["id"])
        await run_transform(ctx(), run2["jobs"][0]["id"])
    hashes = {json.loads(c.request.content)["case_id_hash"] for c in route.calls}
    assert hashes == {case_id_hash(master_key(), case_id)}


@pytest.mark.parametrize("patch", [{"status": "closed"}, {"review_date": "2020-01-01"}])
async def test_datos_personales_exigen_base_juridica(admin: Client, patch: dict[str, str]) -> None:
    await server_with_manifest(admin)
    case_id, gid, ids = await graph_with(admin, ("rastro.Domain", "example.com"))
    assert (await start(admin, gid, CORREOS_ID, ids)).status_code == 202
    assert (await admin.patch(f"/api/cases/{case_id}", json=patch)).status_code == 200
    r = await start(admin, gid, CORREOS_ID, ids)
    assert (r.status_code, r.json()["detail"]) == (403, "legal_basis_required")


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(401, json={"error": "token malo"}), "token del servidor remoto rechazado"),
        (httpx.Response(500, json={"error": "la fuente falló"}), "la fuente falló"),
        (httpx.Response(404, json={"error": "transform desconocido"}), "transform desconocido"),
        (httpx.Response(500, text="<html>"), "el servidor remoto respondió 500"),
        (httpx.Response(400, json={"error": f"eco {TOKEN}"}), "eco ***"),
        (httpx.Response(200, content=BIG), "la respuesta del servidor remoto pasa de 5 MiB"),
        (httpx.Response(200, json=[]), "respuesta del servidor remoto no válida"),
    ],
)
async def test_errores_del_servidor_remoto(
    admin: Client, response: httpx.Response, error: str
) -> None:
    await server_with_manifest(admin)
    _, _, run = await launch(admin)
    with respx.mock() as mock:
        mock.post(RUN_URL).mock(return_value=response)
        assert await run_transform(ctx(), run["jobs"][0]["id"]) == "error"
    job = await job_of(admin, run)
    assert job["error"] == error and TOKEN not in job["error"]


async def test_error_largo_se_recorta_a_500(admin: Client) -> None:
    await server_with_manifest(admin)
    _, _, run = await launch(admin)
    with respx.mock() as mock:
        mock.post(RUN_URL).mock(return_value=httpx.Response(500, json={"error": "e" * 2000}))
        await run_transform(ctx(), run["jobs"][0]["id"])
    assert len((await job_of(admin, run))["error"]) == 500


async def test_tipo_no_declarado_y_limite(admin: Client) -> None:
    await server_with_manifest(admin)
    _, gid, run = await launch(admin)
    drain, events = await collect(run["id"])
    entities = [phrase(f"frase {i}") for i in range(15)]
    entities += [{"type": "rastro.IPv4Address", "value": "192.0.2.1"}, {"type": "rastro.Phrase"}]
    with respx.mock() as mock:
        mock.post(RUN_URL).mock(return_value=httpx.Response(200, json={"entities": entities}))
        assert await run_transform(ctx(), run["jobs"][0]["id"]) == "done"
    await drain()
    st = await state(admin, gid)
    assert sum(e["type_id"] == "rastro.Phrase" for e in st["entities"]) == 12
    assert not any(e["type_id"] == "rastro.IPv4Address" for e in st["entities"])
    logs = " | ".join(e["message"] for e in events if e["type"] == "log")
    assert "no declarado en outputs" in logs and "mal formada" in logs
    assert "límite de 12 resultados alcanzado (15 recibidos)" in logs


async def test_servidor_desactivado_quita_sus_transforms(admin: Client) -> None:
    server = await server_with_manifest(admin)
    _, gid, run = await launch(admin)
    r = await admin.patch(f"/api/admin/remote-servers/{server['id']}", json={"enabled": False})
    assert r.status_code == 200
    ids = {t["id"] for t in (await admin.get("/api/transforms")).json()}
    assert SALUDO_ID not in ids and CORREOS_ID not in ids
    eid = (await state(admin, gid))["entities"][0]["id"]
    r = await start(admin, gid, SALUDO_ID, [eid])
    assert (r.status_code, r.json()["detail"]) == (404, "transform_not_found")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(RUN_URL).mock(return_value=httpx.Response(200, json={}))
        assert await run_transform(ctx(), run["jobs"][0]["id"]) == "error"
    assert route.call_count == 0
    assert "ya no está instalado" in (await job_of(admin, run))["error"]


async def test_ssrf_en_la_ejecucion(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(admin_remote, "egress_allow", lambda: ("10.0.0.0/8",))
    await server_with_manifest(admin, url="http://10.1.2.3:8090")
    _, _, run = await launch(admin)
    _, _, run_ok = await launch(admin)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post("http://10.1.2.3:8090/run/dominio_a_saludo").mock(
            return_value=httpx.Response(200, json={"entities": [phrase("hola")]})
        )
        assert await run_transform(ctx(), run["jobs"][0]["id"]) == "error"
        assert route.call_count == 0
        assert await run_transform(ctx(("10.0.0.0/8",)), run_ok["jobs"][0]["id"]) == "done"
    assert "destino bloqueado" in (await job_of(admin, run))["error"]


async def test_token_que_no_se_descifra_falla_el_job(admin: Client) -> None:
    await server_with_manifest(admin)
    _, _, run = await launch(admin)
    bad = {**ctx(), "master": b"\x09" * 32}
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(RUN_URL).mock(return_value=httpx.Response(200, json={}))
        assert await run_transform(bad, run["jobs"][0]["id"]) == "error"
    assert route.call_count == 0
    assert (await job_of(admin, run))["error"] == UNDECRYPTABLE
