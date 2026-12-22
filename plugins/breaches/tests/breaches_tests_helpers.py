"""Ayudas de las pruebas del paquete `breaches`."""

from pathlib import Path
from typing import Any

import httpx

from rastro_sdk import InEntity, TransformSpec
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
TID = "breaches.xposedornot.email"
EMAIL = "ana.ruiz@ejemplo.example"
CHECK = "https://api.xposedornot.com/v1/check-email/"
_SPECS: dict[str, TransformSpec] = {}


def spec() -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[TID]


async def run(value: str = EMAIL, *, limit: int = 12) -> tuple[list[Any], FakeContext]:
    s = spec()
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=limit, settings=s.settings_defaults(), http=http)
        out = await s.func(InEntity("rastro.EmailAddress", value, {}, "e1"), ctx)
    return list(out), ctx
