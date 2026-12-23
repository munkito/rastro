"""Ayudas de las pruebas del paquete `people`."""

import json
from pathlib import Path
from typing import Any

import httpx

from rastro_sdk import InEntity, TransformSpec
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
GH = "https://api.github.com"
GRAVATAR = "https://api.gravatar.com/v3/profiles/"
USER_TID = "people.github.username"
EMAILS_TID = "people.github.commit_emails"
GRAVATAR_TID = "people.gravatar.email"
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
    key: str | None = None,
    limit: int = 12,
) -> tuple[list[Any], FakeContext]:
    s = spec(tid)
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=limit, settings=s.settings_defaults(), http=http, api_key=key)
        out = await s.func(InEntity(type_id, value, {}, "e1"), ctx)
    return list(out), ctx


def everything(out: list[Any], ctx: FakeContext) -> str:
    """Todo lo que sale de un transform: propiedades, valores, log y procedencia."""
    rows = [(o.type_id, o.value, o.link_label, o.properties) for o in out]
    return json.dumps(rows, default=str) + repr(ctx.logs) + repr(ctx.raws)


def by_type(out: list[Any], type_id: str) -> list[Any]:
    return [o for o in out if o.type_id == type_id]


async def failure(tid: str, type_id: str, value: str, **kw: Any) -> Exception:
    """Ejecuta el transform y devuelve la excepción que lanza (falla si no lanza ninguna)."""
    try:
        await run(tid, type_id, value, **kw)
    except Exception as exc:
        return exc
    raise AssertionError("el transform no lanzó ningún error")
