"""`Retry-After` no finito (nan/inf/1e309) no llega al reloj del bucle de eventos (F9)."""

from collections.abc import AsyncIterator

import httpx
import pytest

from rastro_api.core.transforms.http import _retry_after
from rastro_api.core.transforms.source_limits import retry_after_of


@pytest.fixture(autouse=True)
async def clean() -> AsyncIterator[None]:
    yield


@pytest.mark.parametrize("raw", ["nan", "NaN", "inf", "-inf", "1e309", "Infinity"])
def test_http_retry_after_rejects_non_finite(raw: str) -> None:
    assert _retry_after(httpx.Response(503, headers={"Retry-After": raw})) is None


@pytest.mark.parametrize("raw", ["nan", "NaN", "inf", "-inf", "1e309", "Infinity"])
def test_quota_retry_after_rejects_non_finite(raw: str) -> None:
    assert retry_after_of(httpx.Response(429, headers={"Retry-After": raw})) is None


def test_finite_values_still_clamped() -> None:
    assert _retry_after(httpx.Response(503, headers={"Retry-After": "3"})) == 3.0
    assert _retry_after(httpx.Response(503, headers={"Retry-After": "999"})) == 60.0
    assert retry_after_of(httpx.Response(429, headers={"Retry-After": "120"})) == 120.0
