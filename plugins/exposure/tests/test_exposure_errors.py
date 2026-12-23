"""Errores comunes de todos los transforms: clave rechazada, cuota, 404, JSON roto y secretos."""

import httpx
import pytest
import respx
from exposure_tests_helpers import KEY, run_raw

from rastro_sdk.errors import QuotaExhausted

CASES = [
    ("exposure.censys.host", "rastro.IPv4Address", "203.0.113.10", "api.platform.censys.io"),
    (
        "exposure.securitytrails.subdomains",
        "rastro.Domain",
        "ejemplo.com",
        "api.securitytrails.com",
    ),
    (
        "exposure.securitytrails.dns_history",
        "rastro.Domain",
        "ejemplo.com",
        "api.securitytrails.com",
    ),
    ("exposure.netlas.host", "rastro.IPv4Address", "203.0.113.10", "app.netlas.io"),
    ("exposure.criminalip.ip", "rastro.IPv4Address", "203.0.113.10", "api.criminalip.io"),
]


@respx.mock
@pytest.mark.parametrize(("tid", "type_id", "value", "host"), CASES)
async def test_error_paths(tid: str, type_id: str, value: str, host: str) -> None:
    route = respx.route(host=host)
    route.mock(return_value=httpx.Response(401, text=f"clave {KEY} mala"))
    with pytest.raises(Exception, match="rechazada") as exc:
        await run_raw(tid, type_id, value)
    assert KEY not in str(exc.value)
    route.mock(return_value=httpx.Response(429, headers={"retry-after": "5"}))
    with pytest.raises(QuotaExhausted):
        await run_raw(tid, type_id, value)
    route.mock(return_value=httpx.Response(404))
    assert (await run_raw(tid, type_id, value))[0] == []
    route.mock(return_value=httpx.Response(200, content=b"<html>"))
    with pytest.raises(Exception, match="JSON") as exc:
        await run_raw(tid, type_id, value)
    assert KEY not in str(exc.value)
    route.mock(return_value=httpx.Response(200, json=[1, 2]))
    with pytest.raises(Exception, match="inesperada"):
        await run_raw(tid, type_id, value)
    route.mock(return_value=httpx.Response(500, text=KEY))
    with pytest.raises(Exception, match="500") as exc:
        await run_raw(tid, type_id, value)
    assert KEY not in str(exc.value)
    route.mock(return_value=httpx.Response(200, json={}))
    assert (await run_raw(tid, type_id, value))[0] == []


@pytest.mark.parametrize(("tid", "type_id", "value", "host"), CASES)
async def test_missing_key(tid: str, type_id: str, value: str, host: str) -> None:
    with pytest.raises(Exception, match="falta la clave"):
        await run_raw(tid, type_id, value, key=None)
