"""Transforms TRX de punta a punta (F6 · E4): lanzamiento y job del worker con respx."""

import json
import xml.etree.ElementTree as ET

import httpx
import pytest
import respx

from rastro_worker.execute import run_transform
from tests.conftest import Client
from tests.graph_api_helpers import state
from tests.test_remote_run import ctx, job_of, launch
from tests.test_transforms_runs_api import start
from tests.test_worker_execute import collect
from tests.trx_fixtures import (
    TRX_TOKEN,
    TRX_URL,
    entity_xml,
    response_xml,
    trx_with_transforms,
    ui,
)

INVERTIR_ID = "remote.trx.invertir"
CORREOS_ID = "remote.trx.correos"
RUN_URL = f"{TRX_URL}/run/DominioAFraseInvertida"
LABEL = '<Field Name="link#maltego.link.label">al revés</Field>'


def ok(body: bytes) -> httpx.Response:
    return httpx.Response(200, content=body, headers={"Content-Type": "text/xml"})


async def test_ejecucion_de_punta_a_punta(admin: Client) -> None:
    await trx_with_transforms(admin, token=TRX_TOKEN)
    _, gid, run = await launch(admin, INVERTIR_ID, settings={"fallar": False})
    drain, events = await collect(run["id"])
    reply = response_xml(
        entity_xml("maltego.Phrase", "moc.elpmaxe", LABEL + '<Field Name="origen">ej</Field>'),
        ui("Inform", "1 resultado") + ui("PartialError", "una fuente falló") + ui("Debug", "d"),
    )
    with respx.mock() as mock:
        route = mock.post(RUN_URL).mock(return_value=ok(reply))
        assert await run_transform(ctx(), run["jobs"][0]["id"]) == "done"
    await drain()
    request = route.calls[0].request
    assert request.headers["Authorization"] == f"Bearer {TRX_TOKEN}"
    assert request.headers["Content-Type"].startswith("text/xml")
    sent = ET.fromstring(request.content)  # noqa: S314 (XML propio)
    entity = sent.find("MaltegoTransformRequestMessage/Entities/Entity")
    assert entity is not None and entity.get("Type") == "maltego.Domain"
    assert entity.findtext("Value") == "example.com"
    limits = sent.find("MaltegoTransformRequestMessage/Limits")
    assert limits is not None and limits.get("HardLimit") == "12"
    fields = sent.findall("MaltegoTransformRequestMessage/TransformFields/Field")
    assert {f.get("Name"): f.text for f in fields} == {"fallar": "false"}
    st = await state(admin, gid)
    [ph] = [e for e in st["entities"] if e["type_id"] == "rastro.Phrase"]
    assert ph["value"] == "moc.elpmaxe" and ph["properties"]["origen"] == "ej"
    assert st["links"][0]["label"] == "al revés"
    prov = ph["provenance"][0]
    assert prov["transform_id"] == INVERTIR_ID and prov["source_url"] == RUN_URL
    assert len(prov["raw_response_sha256"]) == 64
    logs = {(e["level"], e["message"]) for e in events if e["type"] == "log"}
    assert {("info", "1 resultado"), ("warning", "una fuente falló"), ("debug", "d")} <= logs
    assert TRX_TOKEN not in json.dumps(events) + json.dumps(st)


async def test_sin_token_no_manda_cabecera(admin: Client) -> None:
    await trx_with_transforms(admin)
    _, _, run = await launch(admin, INVERTIR_ID)
    with respx.mock() as mock:
        route = mock.post(RUN_URL).mock(return_value=ok(response_xml()))
        assert await run_transform(ctx(), run["jobs"][0]["id"]) == "done"
    assert "Authorization" not in route.calls[0].request.headers


async def test_tipo_desconocido_y_tipos_mapeados(admin: Client) -> None:
    await trx_with_transforms(admin)
    _, gid, run = await launch(admin, CORREOS_ID)
    drain, events = await collect(run["id"])
    reply = response_xml(
        entity_xml("maltego.EmailAddress", "ana@example.com")
        + entity_xml("ejemplo.TipoPropio", "propio:1")
        + entity_xml("maltego.IPv4Address", "192.0.2.1")
    )
    with respx.mock() as mock:
        mock.post(f"{TRX_URL}/run/DomainToEmail").mock(return_value=ok(reply))
        assert await run_transform(ctx(), run["jobs"][0]["id"]) == "done"
    await drain()
    st = await state(admin, gid)
    by_type = {e["type_id"]: e for e in st["entities"]}
    assert by_type["rastro.EmailAddress"]["value"] == "ana@example.com"
    assert by_type["rastro.Phrase"]["value"] == "propio:1"
    assert by_type["rastro.Phrase"]["properties"]["trx_type"] == "ejemplo.TipoPropio"
    assert "rastro.IPv4Address" not in by_type  # no está entre los outputs declarados
    logs = " | ".join(e["message"] for e in events if e["type"] == "log")
    assert "no declarado en outputs" in logs


async def test_limite_y_entidades_mal_formadas(admin: Client) -> None:
    await trx_with_transforms(admin)
    _, gid, run = await launch(admin, INVERTIR_ID)
    drain, events = await collect(run["id"])
    many = "".join(entity_xml("maltego.Phrase", f"frase {i}") for i in range(15))
    reply = response_xml(many + entity_xml("maltego.Phrase", ""))
    with respx.mock() as mock:
        mock.post(RUN_URL).mock(return_value=ok(reply))
        assert await run_transform(ctx(), run["jobs"][0]["id"]) == "done"
    await drain()
    st = await state(admin, gid)
    assert sum(e["type_id"] == "rastro.Phrase" for e in st["entities"]) == 12
    logs = " | ".join(e["message"] for e in events if e["type"] == "log")
    assert "límite de 12 resultados alcanzado (15 recibidos)" in logs
    assert "mal formada" in logs


LAUGHS = (
    b'<?xml version="1.0"?><!DOCTYPE m [<!ENTITY a "aaaaaaaaaa">'
    b'<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
    b"<MaltegoMessage><MaltegoTransformResponseMessage><Entities>"
    b'<Entity Type="maltego.Phrase"><Value>&b;</Value></Entity>'
    b"</Entities></MaltegoTransformResponseMessage></MaltegoMessage>"
)
EXCEPTION = (
    b"<MaltegoMessage><MaltegoTransformExceptionMessage><Exceptions>"
    b"<Exception>cuota agotada</Exception></Exceptions>"
    b"</MaltegoTransformExceptionMessage></MaltegoMessage>"
)


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (ok(response_xml("", ui("FatalError", "clave caducada"))), "clave caducada"),
        (ok(EXCEPTION), "cuota agotada"),
        (httpx.Response(500, content=EXCEPTION), "cuota agotada"),
        (httpx.Response(401), "token del servidor remoto rechazado"),
        (httpx.Response(403), "token del servidor remoto rechazado"),
        (httpx.Response(500, text="<html>"), "el servidor TRX respondió 500"),
        (httpx.Response(404, text="no"), "el servidor TRX respondió 404"),
        (ok(LAUGHS), "respuesta TRX rechazada: lleva DTD o entidades"),
        (ok(b"<html><body>hola</body></html>"), "respuesta TRX no válida (no es un mensaje TRX)"),
        (ok(b""), "respuesta TRX vacía"),
        (ok(b"<a>\xff</a>"), "respuesta TRX no válida (XML mal formado)"),
        (ok(b" " * (5 * 1024 * 1024 + 1)), "la respuesta del servidor TRX pasa de 5 MiB"),
        (httpx.Response(204), "respuesta inesperada del servidor TRX (204)"),
    ],
)
async def test_errores_del_servidor_trx(
    admin: Client, response: httpx.Response, error: str
) -> None:
    await trx_with_transforms(admin, token=TRX_TOKEN)
    _, gid, run = await launch(admin, INVERTIR_ID)
    with respx.mock() as mock:
        mock.post(RUN_URL).mock(return_value=response)
        assert await run_transform(ctx(), run["jobs"][0]["id"]) == "error"
    job = await job_of(admin, run)
    assert job["error"] == error
    assert len((await state(admin, gid))["entities"]) == 1


async def test_error_fatal_con_el_token_se_tacha(admin: Client) -> None:
    await trx_with_transforms(admin, token=TRX_TOKEN)
    _, _, run = await launch(admin, INVERTIR_ID)
    reply = response_xml("", ui("FatalError", f"eco {TRX_TOKEN}"))
    with respx.mock() as mock:
        mock.post(RUN_URL).mock(return_value=ok(reply))
        await run_transform(ctx(), run["jobs"][0]["id"])
    assert (await job_of(admin, run))["error"] == "eco ***"


async def test_ssrf_en_la_ejecucion(admin: Client) -> None:
    await trx_with_transforms(admin, url="http://10.1.2.3:8091")
    _, _, run = await launch(admin, INVERTIR_ID)
    _, _, run_ok = await launch(admin, INVERTIR_ID)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post("http://10.1.2.3:8091/run/DominioAFraseInvertida").mock(
            return_value=ok(response_xml(entity_xml("maltego.Phrase", "x")))
        )
        assert await run_transform(ctx(), run["jobs"][0]["id"]) == "error"
        assert route.call_count == 0
        assert await run_transform(ctx(("10.0.0.0/8",)), run_ok["jobs"][0]["id"]) == "done"
    assert "destino bloqueado" in (await job_of(admin, run))["error"]


async def test_datos_personales_exigen_base_juridica(admin: Client) -> None:
    await trx_with_transforms(admin)
    case_id, gid, _ = await launch(admin, CORREOS_ID)
    r = await admin.patch(f"/api/cases/{case_id}", json={"status": "closed"})
    assert r.status_code == 200
    eid = (await state(admin, gid))["entities"][0]["id"]
    r = await start(admin, gid, CORREOS_ID, [eid])
    assert (r.status_code, r.json()["detail"]) == (403, "legal_basis_required")
