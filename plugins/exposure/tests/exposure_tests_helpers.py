"""Ayudas compartidas de las pruebas del paquete `exposure` (sin `conftest.py`, como `infra`)."""

import json
from pathlib import Path
from typing import Any

import httpx

from rastro_sdk import InEntity, OutEntity, TransformSpec
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
KEY = "test-key-123"
_SPECS: dict[str, TransformSpec] = {}


def spec(tid: str) -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


async def run_raw(
    tid: str, type_id: str, value: str, *, key: str | None = KEY, limit: int = 50
) -> tuple[list[OutEntity], FakeContext]:
    s = spec(tid)
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=limit, settings=s.settings_defaults(), api_key=key, http=http)
        out = await s.func(InEntity(type_id, value, {}, "e1"), ctx)
    return list(out), ctx


def dump(out: list[OutEntity], ctx: FakeContext) -> str:
    """Todo lo que el transform deja a la vista: entidades, registros y URL de `raw`."""
    return json.dumps([vars(e) for e in out], default=str) + str(ctx.logs) + str(ctx.raws)


def pairs(out: list[OutEntity]) -> list[tuple[str, str]]:
    return [(e.type_id, e.value) for e in out]


def props(out: list[OutEntity], type_id: str, value: str) -> dict[str, Any]:
    return next(e.properties for e in out if (e.type_id, e.value) == (type_id, value))
