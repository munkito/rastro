"""Fixtures para probar los transforms del paquete con respuestas grabadas (respx), sin red."""

from typing import Any

import httpx
import pytest
from core_tests_helpers import Run, spec

from rastro_sdk import InEntity
from rastro_sdk.testing import FakeContext

__all__ = ["Run", "spec"]


async def run(
    tid: str,
    type_id: str,
    value: str,
    *,
    limit: int = 12,
    api_key: str | None = None,
    **settings: Any,
) -> tuple[list[tuple[str, str, str]], FakeContext]:
    """Ejecuta el transform y devuelve (tipo, valor, etiqueta del enlace) de cada resultado."""
    s = spec(tid)
    async with httpx.AsyncClient(follow_redirects=True) as http:
        ctx = FakeContext(
            limit=limit, api_key=api_key, settings={**s.settings_defaults(), **settings}, http=http
        )
        out = await s.func(InEntity(type_id, value, {}, "e1"), ctx)
    return [(r.type_id, r.value, r.link_label) for r in out], ctx


@pytest.fixture(name="run")
def run_fixture() -> Run:
    return run
