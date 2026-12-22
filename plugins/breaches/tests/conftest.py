"""Cuota diaria propia a cero y reloj fijo en cada prueba de `breaches`."""

from datetime import UTC, datetime
from typing import Any

import pytest
from breaches_tests_helpers import spec


@pytest.fixture(autouse=True)
def fresh_quota(monkeypatch: pytest.MonkeyPatch) -> Any:
    mod = spec().func.__globals__
    clock = {"now": datetime(2026, 12, 22, 22, 0, tzinfo=UTC)}
    monkeypatch.setitem(mod, "now", lambda: clock["now"])
    monkeypatch.setitem(mod, "_day", "")
    monkeypatch.setitem(mod, "_used", 0)
    return clock
