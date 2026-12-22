"""SEC EDGAR: nombre → CIK con el conjunto `sec_tickers` y presentaciones de data.sec.gov (grabadas)."""
# ruff: noqa: E501 - líneas de datos grabados (texto del BORME, JSON) y azar con semilla

from typing import Any

import httpx
import pytest
import respx
from registries_tests_helpers import PKG, load_json, run, spec

from rastro_sdk.datasets import DatasetAccessError, DatasetNotReady, DatasetRecordIn
from rastro_sdk.errors import QuotaExhausted
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext

TID = "registries.sec.organization"
DS = "registries.sec_tickers"
URL = "https://data.sec.gov/submissions/CIK0000320193.json"


def tickers(*rows: tuple[int, str, str]) -> dict[str, list[DatasetRecordIn]]:
    return {
        DS: [
            DatasetRecordIn(
                f"{cik:010d}", title, "organization", data={"cik": f"{cik:010d}", "tickers": [t]}
            )
            for cik, title, t in rows
        ]
    }


APPLE = tickers(
    (320193, "Apple Inc.", "AAPL"),
    (789019, "MICROSOFT CORP", "MSFT"),
    (1652044, "Alphabet Inc.", "GOOGL"),
)


def test_declaracion() -> None:
    s = spec(TID)
    assert s.datasets == (DS,) and s.source_id == "sec" and s.personal_data is False
    assert s.cache_ttl == 86400 and s.active is False and s.requires_api_key is None


@respx.mock
async def test_nombre_a_cik_y_presentaciones() -> None:
    route = respx.get(URL).mock(
        return_value=httpx.Response(200, json=load_json("sec_submissions_apple.json"))
    )
    out, ctx = await run(TID, "rastro.Company", "APPLE INC", datasets=APPLE)
    assert route.called and len(ctx.raws) == 1
    (me,) = out
    assert (me.type_id, me.value) == ("rastro.Company", "APPLE INC")
    p = me.properties
    assert p["cik"] == "0000320193" and p["tickers"] == ["AAPL"] and p["exchanges"] == ["Nasdaq"]
    assert p["sic"] == "3571" and p["sic_description"] == "Electronic Computers"
    assert p["state_of_incorporation"] == "CA" and p["fiscal_year_end"] == "0928"
    assert p["sec_match"] == "Apple Inc." and p["sec_match_score"] == 100
    filings = p["recent_filings"]
    assert len(filings) == 20 and filings[0]["form"] == "8-K"
    assert filings[0]["url"].startswith(
        "https://www.sec.gov/Archives/edgar/data/320193/000032019324000124/doc0.htm"
    )
    assert "ein" not in p


@respx.mock
async def test_con_propiedad_cik_no_necesita_el_conjunto() -> None:
    route = respx.get(URL).mock(
        return_value=httpx.Response(200, json=load_json("sec_submissions_apple.json"))
    )
    out, _ = await run(TID, "rastro.Organization", "Lo que sea", properties={"cik": "320193"})
    assert route.called and out[0].properties["cik"] == "0000320193"


@pytest.mark.parametrize("cik", ["abc", "12345678901", "-1", "1 2", "1e3"])
@respx.mock
async def test_cik_invalido_sin_peticion(cik: str) -> None:
    route = respx.get(url__startswith="https://data.sec.gov").mock(
        return_value=httpx.Response(200, json={})
    )
    with pytest.raises(Exception, match="CIK"):
        await run(TID, "rastro.Organization", "X", properties={"cik": cik}, datasets=APPLE)
    assert route.call_count == 0


@respx.mock
async def test_nombre_que_no_esta_en_la_lista_da_cero_sin_peticion() -> None:
    route = respx.get(url__startswith="https://data.sec.gov").mock(
        return_value=httpx.Response(200, json={})
    )
    out, ctx = await run(TID, "rastro.Company", "Panadería Pepe SL", datasets=APPLE)
    assert out == [] and route.call_count == 0 and any("no está" in m for _, m in ctx.logs)


@respx.mock
async def test_nombre_parecido_pero_distinto_no_pasa_el_umbral() -> None:
    respx.get(url__startswith="https://data.sec.gov").mock(
        return_value=httpx.Response(200, json={})
    )
    out, _ = await run(TID, "rastro.Company", "Appel Industries", datasets=APPLE)
    assert out == []


@respx.mock
async def test_empate_avisa_y_usa_el_primero_por_clave() -> None:
    ds = tickers((2, "Acme Corp", "ACM"), (1, "Acme Corp", "ACME"))
    respx.get("https://data.sec.gov/submissions/CIK0000000001.json").mock(
        return_value=httpx.Response(200, json={"name": "Acme Corp", "tickers": ["ACME"]})
    )
    out, ctx = await run(TID, "rastro.Company", "Acme Corp", datasets=ds)
    assert out[0].properties["cik"] == "0000000001"
    assert any("puntúan" in m for _, m in ctx.logs)


@pytest.mark.parametrize("score", [59, 101, 0, -3, True, "90", 90.5])
async def test_min_score_fuera_de_rango_es_error_de_setting_sin_peticion(score: Any) -> None:
    with respx.mock(assert_all_called=False) as router:
        route = router.get(url__startswith="https://data.sec.gov").mock(
            return_value=httpx.Response(200, json={})
        )
        with pytest.raises(Exception, match="min_score"):
            await run(TID, "rastro.Company", "Apple Inc.", datasets=APPLE, min_score=score)
        assert route.call_count == 0


async def test_conjunto_sin_descargar() -> None:
    with pytest.raises(DatasetNotReady):
        await run(TID, "rastro.Company", "Apple Inc.")


async def test_el_transform_no_puede_leer_otro_conjunto() -> None:
    s = spec(TID)
    assert s.datasets == (DS,)
    ctx = FakeContext()
    ctx.datasets.allowed = set(s.datasets)
    with pytest.raises(DatasetAccessError):
        await ctx.datasets.search("registries.borme", "x")


@pytest.mark.parametrize(
    ("status", "headers", "text"),
    [(403, {}, "RASTRO_CONTACT_EMAIL"), (404, {}, "no tiene ese CIK"), (500, {}, "respondió 500")],
)
@respx.mock
async def test_errores_de_la_sec(status: int, headers: dict[str, str], text: str) -> None:
    respx.get(URL).mock(return_value=httpx.Response(status, headers=headers))
    with pytest.raises(Exception, match=text):
        await run(TID, "rastro.Company", "Apple Inc.", datasets=APPLE)


@respx.mock
async def test_429_es_cuota_con_espera() -> None:
    respx.get(URL).mock(return_value=httpx.Response(429, headers={"Retry-After": "30"}))
    with pytest.raises(QuotaExhausted) as exc:
        await run(TID, "rastro.Company", "Apple Inc.", datasets=APPLE)
    assert (exc.value.source, exc.value.retry_after) == ("registries.sec", 30.0)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"filings": None},
        {"filings": {"recent": None}},
        {"filings": {"recent": {"form": "8-K"}}},
        {
            "filings": {
                "recent": {
                    "form": ["8-K"],
                    "filingDate": [],
                    "accessionNumber": [],
                    "primaryDocument": [],
                }
            }
        },
        {
            "filings": {
                "recent": {
                    "form": [1, None],
                    "filingDate": ["2024-01-01"] * 2,
                    "accessionNumber": ["x"] * 2,
                    "primaryDocument": ["a"] * 2,
                }
            }
        },
        {"tickers": "AAPL", "exchanges": None, "sic": None, "name": 5},
    ],
)
@respx.mock
async def test_respuesta_con_forma_rara_no_revienta(body: dict[str, Any]) -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, json=body))
    out, _ = await run(TID, "rastro.Company", "Apple Inc.", datasets=APPLE)
    assert len(out) == 1 and out[0].properties["cik"] == "0000320193"
    assert "recent_filings" not in out[0].properties or all(
        "form" in f for f in out[0].properties["recent_filings"]
    )


@respx.mock
async def test_documento_con_caracteres_raros_no_genera_url() -> None:
    body = {
        "filings": {
            "recent": {
                "form": ["8-K"],
                "filingDate": ["2024-01-02"],
                "accessionNumber": ["0000320193-24-000001"],
                "primaryDocument": ["../../x?y=1"],
            }
        }
    }
    respx.get(URL).mock(return_value=httpx.Response(200, json=body))
    out, _ = await run(TID, "rastro.Company", "Apple Inc.", datasets=APPLE)
    (f,) = out[0].properties["recent_filings"]
    assert "url" not in f and f["accession"] == "0000320193-24-000001"


@respx.mock
async def test_respuesta_que_no_es_un_objeto() -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, json=[1, 2]))
    with pytest.raises(Exception, match="inesperada"):
        await run(TID, "rastro.Company", "Apple Inc.", datasets=APPLE)


def test_la_fuente_exige_contacto_y_el_conjunto_tambien() -> None:

    manifest = load_manifest(PKG).manifest
    sources = {s["id"]: s for s in manifest["sources"]}
    assert (
        sources["sec"]["user_agent"] == "contact" and sources["wikidata"]["user_agent"] == "contact"
    )
    assert sources["sec"]["rate_limits"] == ["10/s"]
    ds = {d["id"]: d for d in manifest["datasets"]}
    assert ds["sec_tickers"]["source"] == "sec" and ds["sec_tickers"]["hosts"] == ["www.sec.gov"]
