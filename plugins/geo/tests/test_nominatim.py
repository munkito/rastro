"""Nominatim: dirección ↔ coordenadas con respuestas grabadas, contacto, 1/s y cuota."""

import asyncio
import itertools
from typing import Any

import httpx
import pytest
import respx
from geo_tests_helpers import REVERSE, SEARCH, TO_ADDR, TO_LOC, Ctx, run, spec

from rastro_sdk.errors import QuotaExhausted
from rastro_sdk.testing import FakeContext

HIT = {
    "lat": "40.4168000",
    "lon": "-3.7038000",
    "display_name": "Calle Mayor 1, Centro, Madrid, 28013, España",
}
REV = {
    "display_name": "1, Calle Mayor, Centro, Madrid, 28013, España",
    "address": {"house_number": "1", "road": "Calle Mayor", "city": "Madrid", "postcode": "28013"},
}


@pytest.mark.parametrize("tid", [TO_LOC, TO_ADDR])
def test_specs(tid: str) -> None:
    s = spec(tid)
    assert s.personal_data is True and s.active is False and s.source_id == "nominatim"
    assert s.cache_ttl == 30 * 86400 and s.rate_limit == "1/s"
    assert "OpenStreetMap" in (s.disclaimer or "") and "ODbL" in (s.disclaimer or "")


@respx.mock
async def test_address_to_location() -> None:
    route = respx.get(SEARCH).mock(
        return_value=httpx.Response(200, json=[HIT, HIT, {"lat": "x", "lon": "1"}, "basura"])
    )
    out, ctx = await run(TO_LOC, "rastro.Address", "  Calle Mayor 1,\n Madrid ")
    assert len(out) == 1
    loc = out[0]
    assert (loc.type_id, loc.value, loc.link_label) == (
        "rastro.Location",
        "40.4168, -3.7038",
        "ubicada en",
    )
    assert loc.properties["latitude"] == 40.4168 and loc.properties["longitude"] == -3.7038
    assert loc.properties["display_name"].startswith("Calle Mayor 1")
    params = route.calls[0].request.url.params
    assert params["q"] == "Calle Mayor 1, Madrid" and params["format"] == "jsonv2"
    assert len(ctx.raws) == 1


@respx.mock
async def test_no_results_is_empty_and_out_of_range_dropped() -> None:
    respx.get(SEARCH).mock(
        return_value=httpx.Response(
            200, json=[{"lat": "91", "lon": "0"}, {"lat": "0", "lon": "181"}]
        )
    )
    out, _ = await run(TO_LOC, "rastro.Address", "nada")
    assert out == []


@respx.mock
async def test_location_to_address_from_properties_and_from_value() -> None:
    route = respx.get(REVERSE).mock(return_value=httpx.Response(200, json=REV))
    out, _ = await run(
        TO_ADDR, "rastro.Location", "x", props={"latitude": 40.4168, "longitude": -3.7038}
    )
    addr = out[0]
    assert (addr.type_id, addr.link_label) == ("rastro.Address", "dirección")
    assert addr.value.startswith("1, Calle Mayor")
    assert addr.properties == {"street": "Calle Mayor 1", "city": "Madrid", "postal_code": "28013"}
    out, _ = await run(TO_ADDR, "rastro.Location", "40.4168, -3.7038")
    assert route.calls[-1].request.url.params["lat"] == "40.4168" and len(out) == 1


@respx.mock
async def test_reverse_without_address_and_bad_coordinates() -> None:
    respx.get(REVERSE).mock(return_value=httpx.Response(200, json={"error": "Unable to geocode"}))
    assert (await run(TO_ADDR, "rastro.Location", "0, 0"))[0] == []
    for bad in ("sin coordenadas", "95, 0", "0, 200"):
        with pytest.raises(Exception, match="coordenadas válidas"):
            await run(TO_ADDR, "rastro.Location", bad)


@pytest.mark.parametrize("tid,kind", [(TO_LOC, "rastro.Address"), (TO_ADDR, "rastro.Location")])
@pytest.mark.parametrize("contact", [None, "", "   "])
@respx.mock
async def test_missing_contact_fails_without_request(
    tid: str, kind: str, contact: str | None
) -> None:
    with pytest.raises(Exception, match="RASTRO_CONTACT_EMAIL"):
        await run(tid, kind, "40.4, -3.7", contact=contact)
    assert respx.calls.call_count == 0


@respx.mock
async def test_context_without_contact_attribute_defers_to_core() -> None:
    respx.get(SEARCH).mock(return_value=httpx.Response(200, json=[HIT]))
    s = spec(TO_LOC)
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=5, settings={}, http=http)
        from rastro_sdk import InEntity

        out = await s.func(InEntity("rastro.Address", "Calle Mayor 1", {}, "e1"), ctx)
    assert len(out) == 1


@respx.mock
async def test_query_too_long_or_empty_fails_without_request() -> None:
    for bad in ("", "  ", "x" * 301):
        with pytest.raises(Exception, match="entre 1 y 300"):
            await run(TO_LOC, "rastro.Address", bad)
    assert respx.calls.call_count == 0


@respx.mock
async def test_rate_limit_429_is_source_quota_and_403_a_clear_block() -> None:
    respx.get(SEARCH).mock(return_value=httpx.Response(429, headers={"Retry-After": "60"}))
    with pytest.raises(QuotaExhausted) as err:
        await run(TO_LOC, "rastro.Address", "x")
    assert err.value.source == "geo.nominatim" and err.value.retry_after == 60
    respx.get(SEARCH).mock(return_value=httpx.Response(403))
    with pytest.raises(Exception, match="bloqueó"):
        await run(TO_LOC, "rastro.Address", "x")


@respx.mock
async def test_network_errors_and_garbage() -> None:
    respx.get(SEARCH).mock(side_effect=httpx.ConnectTimeout("t"))
    with pytest.raises(Exception, match="no responde"):
        await run(TO_LOC, "rastro.Address", "x")
    respx.get(SEARCH).mock(return_value=httpx.Response(200, text="<html>"))
    with pytest.raises(Exception, match="JSON"):
        await run(TO_LOC, "rastro.Address", "x")
    respx.get(SEARCH).mock(return_value=httpx.Response(200, json={"a": 1}))
    with pytest.raises(Exception, match="formato"):
        await run(TO_LOC, "rastro.Address", "x")


@respx.mock
async def test_concurrent_runs_are_spaced_at_least_one_second(fake_clock: Any) -> None:
    seen: list[float] = []

    def reply(request: httpx.Request) -> httpx.Response:
        seen.append(fake_clock.now())
        return httpx.Response(200, json=[HIT])

    respx.get(SEARCH).mock(side_effect=reply)
    await asyncio.gather(*(run(TO_LOC, "rastro.Address", f"Calle {i}") for i in range(4)))
    seen.sort()
    assert len(seen) == 4
    assert all(b - a >= 1.0 for a, b in itertools.pairwise(seen)), seen


def test_ctx_class_exposes_contact() -> None:
    assert Ctx().contact_email == "ops@example.org"


@pytest.mark.parametrize("raw", ["nan", "inf", "-inf", "1e309"])
@respx.mock
async def test_non_finite_retry_after_is_ignored(raw: str) -> None:
    respx.get(SEARCH).mock(return_value=httpx.Response(429, headers={"Retry-After": raw}))
    with pytest.raises(QuotaExhausted) as err:
        await run(TO_LOC, "rastro.Address", "x")
    assert err.value.retry_after is None
