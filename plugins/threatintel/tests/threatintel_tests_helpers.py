"""Ayudas de las pruebas del paquete `threatintel` (F6b-2, E3): sin red, con respx."""

from pathlib import Path

import httpx

from rastro_sdk import InEntity, OutEntity, TransformSpec
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
KEY = "test-key-123"
SHA256 = "a" * 64
MD5 = "b" * 32
_SPECS: dict[str, TransformSpec] = {}


def spec(tid: str) -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


def all_ids() -> list[str]:
    spec("threatintel.urlhaus.host")
    return sorted(_SPECS)


async def run(
    tid: str,
    type_id: str,
    value: str,
    *,
    limit: int = 50,
    key: str | None = KEY,
) -> tuple[list[OutEntity], FakeContext]:
    s = spec(tid)
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=limit, settings=s.settings_defaults(), http=http, api_key=key)
        out = await s.func(InEntity(type_id, value, {}, "e1"), ctx)
    return list(out), ctx


def blob(out: list[OutEntity], ctx: FakeContext) -> str:
    """Todo lo que sale del transform, en un solo texto, para buscar fugas de la clave."""
    return repr([(o.type_id, o.value, o.properties, o.link_label) for o in out]) + repr(
        (ctx.logs, ctx.raws)
    )
