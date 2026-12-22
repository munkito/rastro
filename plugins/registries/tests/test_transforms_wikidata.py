"""Wikidata SPARQL con respuestas grabadas (respx): identificadores, filiales y cargos."""

from typing import Any

import httpx
import pytest
import respx
from registries_tests_helpers import load_json, run, spec, triples

from rastro_sdk.errors import QuotaExhausted

ORG = "registries.wikidata.organization"
PERSON = "registries.wikidata.person"
URL = "https://query.wikidata.org/sparql"


def bindings(*rows: dict[str, str]) -> dict[str, Any]:
    return {
        "results": {
            "bindings": [{k: {"type": "literal", "value": v} for k, v in r.items()} for r in rows]
        }
    }


def item(qid: str, **kw: str) -> dict[str, str]:
    return {"item": f"http://www.wikidata.org/entity/{qid}", "itemLabel": "X", **kw}


def test_declaracion() -> None:
    o, p = spec(ORG), spec(PERSON)
    assert (o.personal_data, p.personal_data) == (False, True)
    assert "Wikidata" in (p.disclaimer or "") and not o.disclaimer
    assert o.source_id == p.source_id == "wikidata" and o.active is False and not o.datasets
    assert o.cache_ttl == p.cache_ttl == 7 * 86400 and o.timeout >= 60
    assert set(o.inputs) == {"rastro.Organization", "rastro.Company"} and p.inputs == (
        "rastro.Person",
    )


@respx.mock
async def test_empresa_identificadores_y_filiales() -> None:
    route = respx.get(URL).mock(
        return_value=httpx.Response(200, json=load_json("wikidata_org_apple.json"))
    )
    out, ctx = await run(ORG, "rastro.Company", "Apple Inc.")
    sent = route.calls.last.request
    assert sent.url.params["format"] == "json" and "Apple Inc." in sent.url.params["query"]
    assert sent.headers["accept"] == "application/sparql-results+json"
    assert triples(out) == [
        ("rastro.Company", "Apple Inc.", ""),
        ("rastro.Organization", "Beats Electronics", "filial"),
        ("rastro.Organization", "Shazam Entertainment", "filial"),
    ]
    assert out[0].properties == {
        "wikidata_id": "Q312",
        "lei": "HWUPKR0MPOU8FGXBT394",
        "cik": "0000320193",
        "website": "https://www.apple.com/",
    }
    assert out[1].properties == {"wikidata_id": "Q900001"}
    assert len(ctx.raws) == 1


@respx.mock
async def test_empresa_con_matriz() -> None:
    rows = [
        item(
            "Q5",
            parent="http://www.wikidata.org/entity/Q6",
            parentLabel="Holding SA",
            website="http://insegura.example/",
        )
    ]
    respx.get(URL).mock(return_value=httpx.Response(200, json=bindings(*rows)))
    out, _ = await run(ORG, "rastro.Organization", "Filial SL")
    assert triples(out)[1] == ("rastro.Organization", "Holding SA", "matriz")
    assert "website" not in out[0].properties  # solo https


@respx.mock
async def test_dos_entidades_con_el_mismo_nombre_no_elige_ninguna() -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, json=bindings(item("Q5"), item("Q7"))))
    out, ctx = await run(ORG, "rastro.Organization", "Acme")
    assert out == [] and any("Q5, Q7" in m for _, m in ctx.logs)


@respx.mock
async def test_sin_resultados() -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, json=bindings()))
    out, ctx = await run(ORG, "rastro.Organization", "Nada SL")
    assert out == [] and any("ninguna entidad" in m for _, m in ctx.logs)


@respx.mock
async def test_persona_cargos_con_fechas() -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, json=load_json("wikidata_person.json")))
    out, _ = await run(PERSON, "rastro.Person", "Ana Ejemplo Prueba")
    (me,) = out
    assert (me.type_id, me.value) == ("rastro.Person", "Ana Ejemplo Prueba")
    assert me.properties["wikidata_id"] == "Q9000" and me.properties["viaf"] == "12345678"
    assert me.properties["positions"] == [
        {"position": "ministra de Hacienda", "start": "2018-06-07", "end": "2023-11-21"},
        {"position": "diputada", "start": "2011-12-13"},
    ]


@respx.mock
async def test_persona_sin_cargos_ni_ids() -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, json=bindings(item("Q9"))))
    out, ctx = await run(PERSON, "rastro.Person", "Fulana")
    assert out[0].properties == {"wikidata_id": "Q9"} and any("no trae" in m for _, m in ctx.logs)


@respx.mock
async def test_consulta_con_nombre_hostil_llega_escapada() -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=bindings()))
    await run(PERSON, "rastro.Person", 'Ana "X" \\ }\nUNION { ?s ?p ?o }')
    query = route.calls.last.request.url.params["query"]
    assert (
        '"Ana \\"X\\" \\\\ } UNION { ?s ?p ?o }"@es' in query
    )  # el salto ya se normaliza a un espacio
    assert query.replace('"Ana \\"X\\" \\\\ } UNION { ?s ?p ?o }"', "<L>").count("SELECT") == 1


@respx.mock
async def test_429_es_cuota() -> None:
    respx.get(URL).mock(return_value=httpx.Response(429, headers={"Retry-After": "45"}))
    with pytest.raises(QuotaExhausted) as exc:
        await run(ORG, "rastro.Organization", "Acme")
    assert (exc.value.source, exc.value.retry_after) == ("registries.wikidata", 45.0)


@pytest.mark.parametrize(
    ("status", "text"),
    [(400, "rechazó"), (500, "falló"), (503, "no está disponible"), (504, "tardó demasiado")],
)
@respx.mock
async def test_errores(status: int, text: str) -> None:
    respx.get(URL).mock(return_value=httpx.Response(status))
    with pytest.raises(Exception, match=text):
        await run(ORG, "rastro.Organization", "Acme")


@pytest.mark.parametrize(
    "body",
    [
        b"<html>",
        b"[]",
        b'{"results": null}',
        b'{"results": {"bindings": "x"}}',
        b'{"results": {"bindings": [null, 3]}}',
    ],
)
@respx.mock
async def test_respuestas_raras(body: bytes) -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, content=body))
    try:
        out, _ = await run(PERSON, "rastro.Person", "Ana")
    except Exception as exc:
        assert "JSON" in str(exc)
    else:
        assert out == []


@pytest.mark.parametrize("value", ["", "  ", "x" * 301])
@pytest.mark.parametrize("tid", [ORG, PERSON])
async def test_nombre_invalido_sin_peticion(tid: str, value: str) -> None:
    with respx.mock(assert_all_called=False) as router:
        route = router.get(URL).mock(return_value=httpx.Response(200, json=bindings()))
        with pytest.raises(Exception, match="nombre"):
            await run(tid, "rastro.Person" if tid == PERSON else "rastro.Company", value)
        assert route.call_count == 0
