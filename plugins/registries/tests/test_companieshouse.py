"""Transforms de Companies House con respuestas grabadas (sin red)."""

import base64
import json
from typing import Any

import httpx
import pytest
import respx
from registries_tests_helpers import PKG, spec

from rastro_sdk import InEntity
from rastro_sdk.errors import QuotaExhausted
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext

API = "https://api.company-information.service.gov.uk"
KEY = "test-key-123"
COMPANY, OFFICERS, PSC = (f"registries.companieshouse.{x}" for x in ("company", "officers", "psc"))
AUTH = "Basic " + base64.b64encode(f"{KEY}:".encode()).decode()

PROFILE = {
    "company_number": "00000006",
    "company_name": "MARKS AND SPENCER PLC",
    "company_status": "active",
    "type": "plc",
    "jurisdiction": "england-wales",
    "date_of_creation": "1893-08-12",
    "registered_office_address": {
        "address_line_1": "Waterside House",
        "address_line_2": "35 North Wharf Road",
        "locality": "London",
        "postal_code": "W2 1NW",
        "country": "United Kingdom",
    },
}
SEARCH = {
    "items": [
        {
            "title": "ACME LIMITED",
            "company_number": "01234567",
            "company_status": "active",
            "date_of_creation": "1990-01-02",
            "address_snippet": "1 High Street, Leeds, LS1 1AA",
        },
        {"title": "ACME HOLDINGS LTD", "company_number": "SC123456"},
        {"title": "SIN NUMERO"},
        "basura",
    ]
}
OFFICERS_BODY = {
    "items": [
        {
            "name": "SMITH, John Michael",
            "officer_role": "director",
            "appointed_on": "2015-03-01",
            "nationality": "British",
            "country_of_residence": "England",
            "date_of_birth": {"month": 4, "year": 1970},
            "address": {"address_line_1": "12 Secret Lane", "postal_code": "ZZ1 1ZZ"},
        },
        {"name": "O'NEILL, Mary", "officer_role": "secretary", "resigned_on": "2020-05-05"},
        {
            "name": "ACME NOMINEES LIMITED",
            "officer_role": "corporate-director",
            "identification": {"legal_form": "ltd"},
        },
        {"officer_role": "director"},
        "basura",
    ]
}
PSC_BODY = {
    "items": [
        {
            "name": "Mr John Michael Smith",
            "kind": "individual-person-with-significant-control",
            "name_elements": {"forename": "John", "surname": "Smith"},
            "nationality": "British",
            "date_of_birth": {"month": 4, "year": 1970},
            "notified_on": "2016-04-06",
            "address": {"address_line_1": "12 Secret Lane"},
        },
        {
            "name": "HOLDCO LTD",
            "kind": "corporate-entity-person-with-significant-control",
            "notified_on": "2017-01-01",
            "ceased_on": "2021-02-02",
        },
        {"name": "x", "kind": "super-secure-person-with-significant-control-statement"},
        {"kind": "individual-person-with-significant-control"},
    ]
}


async def run(
    tid: str,
    value: str,
    *,
    props: dict[str, Any] | None = None,
    type_id: str = "rastro.Company",
    key: str | None = KEY,
    limit: int = 12,
) -> tuple[list[Any], FakeContext]:
    s = spec(tid)
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=limit, settings=s.settings_defaults(), api_key=key, http=http)
        out = await s.func(InEntity(type_id, value, props or {}, "e1"), ctx)
    return list(out), ctx


def dump(out: list[Any], ctx: FakeContext) -> str:
    return json.dumps([vars(e) for e in out], default=str) + str(ctx.logs) + str(ctx.raws)


@respx.mock
async def test_empresa_por_numero_perfil_y_domicilio() -> None:
    route = respx.get(f"{API}/company/00000006").mock(
        return_value=httpx.Response(200, json=PROFILE)
    )
    out, ctx = await run(COMPANY, "6")
    own, addr = out
    assert own.type_id == "rastro.Company" and own.value == "6"
    assert own.properties["company_status"] == "active" and own.properties["company_type"] == "plc"
    assert own.properties["incorporated_on"] == "1893-08-12"
    assert addr.type_id == "rastro.Address" and addr.properties["postal_code"] == "W2 1NW"
    assert addr.value.startswith("Waterside House, 35 North Wharf Road, London")
    assert route.calls.last.request.headers["authorization"] == AUTH
    assert KEY not in dump(out, ctx)
    assert all(KEY not in u and "authorization" not in u.lower() for _, u in ctx.raws)


@respx.mock
async def test_empresa_por_nombre_busca_y_no_adivina() -> None:
    route = respx.get(f"{API}/search/companies").mock(return_value=httpx.Response(200, json=SEARCH))
    out, _ = await run(COMPANY, "Acme", type_id="rastro.Organization")
    assert [(e.type_id, e.value) for e in out] == [
        ("rastro.Company", "ACME LIMITED"),
        ("rastro.Company", "ACME HOLDINGS LTD"),
    ]
    assert out[0].properties["company_number"] == "01234567"
    assert out[0].properties["address"].startswith("1 High Street")
    assert route.calls.last.request.url.params["q"] == "Acme"
    assert route.call_count == 1


@respx.mock
async def test_nombre_sin_resultados() -> None:
    respx.get(f"{API}/search/companies").mock(return_value=httpx.Response(200, json={"items": []}))
    out, ctx = await run(COMPANY, "Nada")
    assert out == [] and ctx.logs


@respx.mock
async def test_empresa_inexistente_404() -> None:
    respx.get(f"{API}/company/99999999").mock(return_value=httpx.Response(404, json={}))
    out, _ = await run(COMPANY, "99999999")
    assert out == []


@respx.mock
async def test_administradores_personas_y_personas_juridicas_sin_direcciones() -> None:
    route = respx.get(f"{API}/company/00000006/officers").mock(
        return_value=httpx.Response(200, json=OFFICERS_BODY)
    )
    out, ctx = await run(OFFICERS, "00000006")
    assert [(e.type_id, e.value, e.link_label) for e in out] == [
        ("rastro.Person", "John Michael Smith", "administrador"),
        ("rastro.Person", "Mary O'Neill", "secretario"),
        ("rastro.Organization", "ACME NOMINEES LIMITED", "administrador (persona jurídica)"),
    ]
    smith = out[0]
    assert smith.properties == {
        "nationality": "British",
        "country_of_residence": "England",
        "birth_year_month": "1970-04",
    }
    assert smith.link_properties == {"appointed_on": "2015-03-01"}
    assert out[1].link_properties == {"resigned_on": "2020-05-05"}
    text = dump(out, ctx)
    assert "Secret Lane" not in text and "ZZ1" not in text and KEY not in text
    assert route.calls.last.request.url.params["items_per_page"] == "12"


@respx.mock
async def test_numero_desde_la_propiedad_company_number() -> None:
    respx.get(f"{API}/company/01234567/officers").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    out, _ = await run(OFFICERS, "ACME LIMITED", props={"company_number": "01234567"})
    assert out == []


@respx.mock
async def test_titulares_reales() -> None:
    respx.get(f"{API}/company/SC123456/persons-with-significant-control").mock(
        return_value=httpx.Response(200, json=PSC_BODY)
    )
    out, ctx = await run(PSC, "sc123456")
    assert [(e.type_id, e.value) for e in out] == [
        ("rastro.Person", "Mr John Michael Smith"),
        ("rastro.Organization", "HOLDCO LTD"),
    ]
    assert out[0].link_properties == {"appointed_on": "2016-04-06"}
    assert out[1].link_properties == {"appointed_on": "2017-01-01", "resigned_on": "2021-02-02"}
    assert "Secret Lane" not in dump(out, ctx)


@pytest.mark.parametrize("tid", [OFFICERS, PSC])
async def test_sin_numero_de_empresa_no_hace_peticion(tid: str) -> None:
    with respx.mock(assert_all_called=False) as mock:
        r = mock.route().mock(return_value=httpx.Response(200, json={}))
        with pytest.raises(Exception, match="número de empresa"):
            await run(tid, "Acme Limited")
    assert r.call_count == 0


@respx.mock
@pytest.mark.parametrize("tid", [COMPANY, OFFICERS, PSC])
@pytest.mark.parametrize("status", [401, 403])
async def test_clave_rechazada(tid: str, status: int) -> None:
    respx.route().mock(return_value=httpx.Response(status, text=f"bad {KEY}"))
    with pytest.raises(Exception, match="rechazada") as exc:
        await run(tid, "00000006")
    assert KEY not in str(exc.value)


@respx.mock
@pytest.mark.parametrize("tid", [COMPANY, OFFICERS, PSC])
async def test_429_es_cuota(tid: str) -> None:
    respx.route().mock(return_value=httpx.Response(429, headers={"Retry-After": "30"}))
    with pytest.raises(QuotaExhausted):
        await run(tid, "00000006")


@respx.mock
@pytest.mark.parametrize("body", [b"<html>", b"[1]", b"null", b""])
async def test_json_mal_formado(body: bytes) -> None:
    respx.route().mock(return_value=httpx.Response(200, content=body))
    with pytest.raises(Exception, match="Companies House"):
        await run(OFFICERS, "00000006")


@respx.mock
async def test_5xx_y_red_sin_la_clave() -> None:
    respx.route().mock(return_value=httpx.Response(500))
    with pytest.raises(Exception, match="500"):
        await run(COMPANY, "00000006")
    respx.route().mock(side_effect=httpx.ConnectError(f"caída {KEY}"))
    with pytest.raises(Exception, match="contactar") as exc:
        await run(COMPANY, "00000006")
    assert KEY not in str(exc.value)


@respx.mock
async def test_campos_hostiles_y_lista_enorme_se_recortan() -> None:
    rows: list[Any] = [
        {"name": f"APELLIDO{n}, Nombre", "officer_role": "director"} for n in range(5000)
    ]
    rows[0] = {
        "name": {"x": 1},
        "officer_role": ["director"],
        "date_of_birth": {"year": "mil", "month": 99},
    }
    rows[1] = {"name": "X, Y", "nationality": 5, "date_of_birth": []}
    respx.route().mock(return_value=httpx.Response(200, json={"items": rows}))
    out, _ = await run(OFFICERS, "00000006", limit=500)
    assert len(out) <= 50
    assert out[0].value == "Y X" and out[0].properties == {}


async def test_sin_clave_falla_sin_peticion() -> None:
    with respx.mock(assert_all_called=False) as mock:
        r = mock.route().mock(return_value=httpx.Response(200, json={}))
        with pytest.raises(Exception, match="falta la clave"):
            await run(COMPANY, "00000006", key=None)
    assert r.call_count == 0


def test_specs_y_manifiesto() -> None:
    for tid, personal in ((COMPANY, False), (OFFICERS, True), (PSC, True)):
        s = spec(tid)
        assert s.active is False and s.requires_api_key == "companieshouse"
        assert s.source_id == "companieshouse" and s.personal_data is personal and s.disclaimer
    src = next(x for x in load_manifest(PKG).manifest["sources"] if x["id"] == "companieshouse")
    assert src["auth"] == "api_key" and src["key_check"]["auth"] == {"in": "basic"}
    assert src["key_check"]["url"].endswith("/company/00000006")
