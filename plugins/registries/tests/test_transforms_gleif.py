"""GLEIF con respuestas grabadas de api.gleif.org (respx), sin red."""

from typing import Any

import httpx
import pytest
import respx
from registries_tests_helpers import load_json, run, spec, triples

from rastro_sdk.errors import QuotaExhausted

TID = "registries.gleif.organization"
API = "https://api.gleif.org/api/v1"
TOTTA = "549300URJH9VSI58CS32"
SANTANDER = "5493006QMFDDMYWIAM13"


def record(
    lei: str,
    name: str,
    *,
    parent: str | None = None,
    status: str = "ACTIVE",
    category: str = "GENERAL",
) -> dict[str, Any]:
    rel: dict[str, Any] = {}
    if parent:
        rel["direct-parent"] = {"links": {"lei-record": f"{API}/lei-records/{lei}/direct-parent"}}
    return {
        "type": "lei-records",
        "id": lei,
        "attributes": {
            "lei": lei,
            "entity": {
                "legalName": {"name": name},
                "legalAddress": {
                    "addressLines": ["C/ MAYOR 1"],
                    "city": "MADRID",
                    "country": "ES",
                    "postalCode": "28001",
                },
                "headquartersAddress": {
                    "addressLines": ["C/ MAYOR 1"],
                    "city": "MADRID",
                    "country": "ES",
                    "postalCode": "28001",
                },
                "jurisdiction": "ES",
                "status": status,
                "category": category,
            },
            "registration": {"status": "ISSUED"},
        },
        "relationships": rel,
    }


def declaracion() -> None:
    s = spec(TID)
    assert s.active is False and s.personal_data is False and s.source_id == "gleif"
    assert s.cache_ttl == 7 * 86400 and s.rate_limit == "1/s" and not s.datasets
    assert set(s.inputs) == {"rastro.Organization", "rastro.Company"}


def test_declaracion() -> None:
    declaracion()


@respx.mock
async def test_busca_por_nombre_y_sigue_la_matriz() -> None:
    search = respx.get(f"{API}/lei-records").mock(
        return_value=httpx.Response(200, json=load_json("gleif_search_totta.json"))
    )
    parent = respx.get(f"{API}/lei-records/{TOTTA}/direct-parent").mock(
        return_value=httpx.Response(200, json=load_json("gleif_santander.json"))
    )
    out, ctx = await run(TID, "rastro.Company", "Banco Santander Totta, S.A.")
    assert (
        search.calls.last.request.url.params["filter[entity.legalName]"]
        == "Banco Santander Totta, S.A."
    )
    assert parent.called
    assert triples(out) == [
        ("rastro.Company", "Banco Santander Totta, S.A.", ""),
        (
            "rastro.Address",
            "RUA DO OURO, 88, SANTA MARIA MAIOR, 1100-053 LISBON, PT",
            "domicilio legal",
        ),
        ("rastro.Organization", "BANCO SANTANDER S.A.", "matriz directa"),
    ]
    me = out[0]
    assert me.properties["lei"] == TOTTA and me.properties["lei_status"] == "ACTIVE"
    assert me.properties["lei_registration"] == "ISSUED" and me.properties["jurisdiction"] == "PT"
    assert out[-1].properties == {"lei": SANTANDER, "country": "ES"}
    assert len(ctx.raws) == 2


@respx.mock
async def test_con_lei_conocido_va_directo() -> None:
    route = respx.get(f"{API}/lei-records/{SANTANDER}").mock(
        return_value=httpx.Response(200, json=load_json("gleif_santander.json"))
    )
    out, _ = await run(
        TID, "rastro.Organization", "Banco Santander", properties={"lei": SANTANDER.lower()}
    )
    assert route.called and out[0].properties["lei"] == SANTANDER
    assert not any(r.link_label.startswith("matriz") for r in out)


@pytest.mark.parametrize("lei", ["CORTO", "5493006QMFDDMYWIAM1X", "5493006QMFDDMYWIAM1", "a b" * 7])
@respx.mock
async def test_lei_invalido_falla_sin_peticion(lei: str) -> None:
    route = respx.get(url__startswith=API).mock(return_value=httpx.Response(200, json={}))
    with pytest.raises(Exception, match="LEI"):
        await run(TID, "rastro.Organization", "X", properties={"lei": lei})
    assert route.call_count == 0


@respx.mock
async def test_varias_con_el_mismo_nombre_prefiere_la_sociedad_general() -> None:
    respx.get(f"{API}/lei-records").mock(
        return_value=httpx.Response(200, json=load_json("gleif_search_santander.json"))
    )
    respx.get(f"{API}/lei-records/{SANTANDER}/direct-parent").mock(return_value=httpx.Response(404))
    out, _ = await run(TID, "rastro.Company", "Banco Santander, S.A.")
    assert out[0].properties["lei"] == SANTANDER


@respx.mock
async def test_ambiguo_no_elige_ninguna() -> None:
    data = {"data": [record("A" * 18 + "11", "ACME SL"), record("B" * 18 + "22", "Acme SL")]}
    respx.get(f"{API}/lei-records").mock(return_value=httpx.Response(200, json=data))
    out, ctx = await run(TID, "rastro.Company", "Acme SL")
    assert out == [] and any("no se elige ninguna" in m for _, m in ctx.logs)


@respx.mock
async def test_sin_coincidencia_exacta_da_cero_resultados() -> None:
    data = {"data": [record("A" * 18 + "11", "ACME PARECIDA SL")]}
    respx.get(f"{API}/lei-records").mock(return_value=httpx.Response(200, json=data))
    out, ctx = await run(TID, "rastro.Company", "Acme SL")
    assert out == [] and any("ninguna entidad" in m for _, m in ctx.logs)


@respx.mock
async def test_sin_resultados_prueba_tambien_la_busqueda_de_texto() -> None:
    route = respx.get(f"{API}/lei-records").mock(
        side_effect=[
            httpx.Response(200, json={"data": []}),
            httpx.Response(200, json={"data": [record("A" * 18 + "11", "ACME SL")]}),
        ]
    )
    out, _ = await run(TID, "rastro.Company", "Acme SL")
    assert route.call_count == 2 and "filter[fulltext]" in route.calls.last.request.url.params
    assert out[0].properties["lei"] == "A" * 18 + "11"


@respx.mock
async def test_cadena_de_matrices_larga_da_directa_y_ultima() -> None:
    leis = [f"{c * 18}0{i}" for i, c in enumerate("ABCD", 1)]
    names = ["HIJA SL", "MADRE SL", "ABUELA SL", "BISABUELA SL"]
    recs = [record(leis[i], names[i], parent=leis[i + 1] if i < 3 else None) for i in range(4)]
    respx.get(f"{API}/lei-records").mock(return_value=httpx.Response(200, json={"data": [recs[0]]}))
    for i in range(3):
        respx.get(f"{API}/lei-records/{leis[i]}/direct-parent").mock(
            return_value=httpx.Response(200, json={"data": recs[i + 1]})
        )
    out, _ = await run(TID, "rastro.Company", "Hija SL")
    assert [(r.value, r.link_label) for r in out if r.link_label.startswith("matriz")] == [
        ("MADRE SL", "matriz directa"),
        ("BISABUELA SL", "matriz última"),
    ]


@respx.mock
async def test_cadena_circular_se_corta() -> None:
    a, b = "A" * 18 + "11", "B" * 18 + "22"
    ra, rb = record(a, "UNO SL", parent=b), record(b, "DOS SL", parent=a)
    respx.get(f"{API}/lei-records").mock(return_value=httpx.Response(200, json={"data": [ra]}))
    parents = respx.get(f"{API}/lei-records/{a}/direct-parent").mock(
        return_value=httpx.Response(200, json={"data": rb})
    )
    loop = respx.get(f"{API}/lei-records/{b}/direct-parent").mock(
        return_value=httpx.Response(200, json={"data": ra})
    )
    out, ctx = await run(TID, "rastro.Company", "Uno SL")
    assert parents.call_count == 1 and loop.call_count == 1
    assert [(r.value, r.link_label) for r in out if r.link_label.startswith("matriz")] == [
        ("DOS SL", "matriz directa")
    ]
    assert any("circular" in m for _, m in ctx.logs)


@respx.mock
async def test_matriz_que_es_ella_misma_se_corta() -> None:
    a = "A" * 18 + "11"
    ra = record(a, "UNO SL", parent=a)
    respx.get(f"{API}/lei-records").mock(return_value=httpx.Response(200, json={"data": [ra]}))
    respx.get(f"{API}/lei-records/{a}/direct-parent").mock(
        return_value=httpx.Response(200, json={"data": ra})
    )
    out, _ = await run(TID, "rastro.Company", "Uno SL")
    assert not any(r.link_label.startswith("matriz") for r in out)


@respx.mock
async def test_cadena_de_mas_de_seis_niveles_tiene_tope() -> None:
    leis = [f"{chr(65 + i) * 18}{i:02d}" for i in range(12)]
    recs = [
        record(leis[i], f"NIVEL {i} SL", parent=leis[i + 1] if i < 11 else None) for i in range(12)
    ]
    respx.get(f"{API}/lei-records").mock(return_value=httpx.Response(200, json={"data": [recs[0]]}))
    for i in range(11):
        respx.get(f"{API}/lei-records/{leis[i]}/direct-parent").mock(
            return_value=httpx.Response(200, json={"data": recs[i + 1]})
        )
    out, ctx = await run(TID, "rastro.Company", "Nivel 0 SL")
    assert [r.value for r in out if r.link_label == "matriz última"] == ["NIVEL 6 SL"]
    assert any("más de 6 niveles" in m for _, m in ctx.logs)


@respx.mock
async def test_enlace_de_matriz_a_otro_host_se_ignora() -> None:
    rec = record(TOTTA, "TOTTA SL")
    rec["relationships"] = {
        "direct-parent": {"links": {"lei-record": "https://evil.example/lei-records/X"}}
    }
    respx.get(f"{API}/lei-records").mock(return_value=httpx.Response(200, json={"data": [rec]}))
    evil = respx.get(url__startswith="https://evil.example").mock(
        return_value=httpx.Response(200, json={})
    )
    out, _ = await run(TID, "rastro.Company", "Totta SL")
    assert evil.call_count == 0 and not any(r.link_label.startswith("matriz") for r in out)


@pytest.mark.parametrize(
    ("status", "headers", "wait"), [(429, {"Retry-After": "120"}, 120.0), (402, {}, None)]
)
@respx.mock
async def test_cuota_agotada(status: int, headers: dict[str, str], wait: float | None) -> None:
    respx.get(f"{API}/lei-records").mock(return_value=httpx.Response(status, headers=headers))
    with pytest.raises(QuotaExhausted) as exc:
        await run(TID, "rastro.Company", "Acme SL")
    assert exc.value.source == "registries.gleif" and exc.value.retry_after == wait


@pytest.mark.parametrize("status", [400, 500, 503])
@respx.mock
async def test_errores_de_la_fuente(status: int) -> None:
    respx.get(f"{API}/lei-records").mock(return_value=httpx.Response(status))
    with pytest.raises(Exception, match=r"GLEIF|gleif"):
        await run(TID, "rastro.Company", "Acme SL")


@pytest.mark.parametrize(
    "body", [b"<html>", b"[]", b"null", b'{"data": "x"}', b'{"data": [1, null, "x"]}']
)
@respx.mock
async def test_respuestas_raras_no_revientan(body: bytes) -> None:
    respx.get(f"{API}/lei-records").mock(return_value=httpx.Response(200, content=body))
    try:
        out, _ = await run(TID, "rastro.Company", "Acme SL")
    except Exception as exc:
        assert "JSON" in str(exc)
    else:
        assert out == []


@respx.mock
async def test_nombre_con_caracteres_raros_va_por_params() -> None:
    route = respx.get(f"{API}/lei-records").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    await run(TID, "rastro.Company", 'Acme & Co "X" ?filter[x]=1#frag')
    sent = route.calls.last.request.url
    assert (
        sent.params["filter[fulltext]"] == 'Acme & Co "X" ?filter[x]=1#frag' and sent.fragment == ""
    )


@pytest.mark.parametrize("value", ["", "   ", "x" * 400])
async def test_nombre_vacio_o_enorme_falla_sin_peticion(value: str) -> None:
    with respx.mock(assert_all_called=False) as router:
        route = router.get(url__startswith=API).mock(return_value=httpx.Response(200, json={}))
        with pytest.raises(Exception, match="nombre"):
            await run(TID, "rastro.Company", value)
        assert route.call_count == 0


@respx.mock
async def test_sede_central_distinta_del_domicilio_legal_sale_aparte() -> None:
    rec = record(TOTTA, "TOTTA SL")
    rec["attributes"]["entity"]["headquartersAddress"] = {
        "addressLines": ["PASEO 9"],
        "city": "SANTANDER",
        "country": "ES",
    }
    respx.get(f"{API}/lei-records").mock(return_value=httpx.Response(200, json={"data": [rec]}))
    out, _ = await run(TID, "rastro.Company", "Totta SL")
    assert [(r.value, r.link_label) for r in out if r.type_id == "rastro.Address"] == [
        ("C/ MAYOR 1, 28001 MADRID, ES", "domicilio legal"),
        ("PASEO 9, SANTANDER, ES", "sede central"),
    ]
