"""Ayudas de las pruebas del paquete `vulns`. Respuestas grabadas en scripts/e2e/stub_data."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx

from rastro_sdk import InEntity, TransformSpec
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
STUB = PKG.parents[1] / "scripts" / "e2e" / "stub_data"
_SPECS: dict[str, TransformSpec] = {}


def spec(tid: str) -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


def stub(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((STUB / f"vulns_{name}.json").read_text(encoding="utf-8"))
    return data


async def execute(
    tid: str, type_id: str, value: str, *, ctx: FakeContext | None = None, limit: int = 12
) -> tuple[Sequence[Any], FakeContext]:
    async with httpx.AsyncClient() as http:
        c = ctx or FakeContext(limit=limit)
        c.http = http
        out = await spec(tid).func(InEntity(type_id, value, {}, "e1"), c)
    return out, c


async def expect_source_error(
    tid: str, type_id: str, value: str, match: str, *, ctx: FakeContext | None = None
) -> None:
    """El transform falla con un `SourceError` cuyo mensaje contiene `match`."""
    try:
        await execute(tid, type_id, value, ctx=ctx)
    except Exception as exc:
        assert type(exc).__name__ == "SourceError", repr(exc)
        assert match in str(exc), str(exc)
        return
    raise AssertionError("no falló")
