"""Fixtures para probar los transforms del paquete con respuestas grabadas (respx), sin red."""

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from rastro_sdk import InEntity, TransformSpec
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
_SPECS: dict[str, TransformSpec] = {}


def spec(tid: str) -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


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


Run = Callable[..., Awaitable[tuple[list[tuple[str, str, str]], FakeContext]]]


@pytest.fixture(name="run")
def run_fixture() -> Run:
    return run
