"""Reloj falso para todas las pruebas de `geo`: el espaciado de 1 s no hace esperar de verdad."""

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from geo_tests_helpers import TO_LOC, spec


@pytest.fixture(autouse=True)
def fake_clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    nm = spec(TO_LOC).func.__globals__["nm"]
    now = [1000.0]

    async def fake_sleep(seconds: float) -> None:
        now[0] += seconds

    monkeypatch.setattr(nm, "clock", lambda: now[0])
    monkeypatch.setattr(nm, "sleep", fake_sleep)
    monkeypatch.setattr(nm, "_next_slot", 0.0)
    yield SimpleNamespace(now=lambda: now[0])
