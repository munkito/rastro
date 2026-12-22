"""Ayudas de las pruebas del paquete `geo`: carga de transforms y ejecución con respx."""

from pathlib import Path
from typing import Any

import httpx

from rastro_sdk import InEntity, TransformSpec
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
_SPECS: dict[str, TransformSpec] = {}
SEARCH = "https://nominatim.openstreetmap.org/search"
REVERSE = "https://nominatim.openstreetmap.org/reverse"
TO_LOC = "geo.nominatim.address_to_location"
TO_ADDR = "geo.nominatim.location_to_address"


def spec(tid: str) -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


class Ctx(FakeContext):
    """FakeContext con el correo de contacto que el núcleo expone (`contact_email`)."""

    contact_email: str | None = "ops@example.org"


async def run(
    tid: str,
    type_id: str,
    value: str,
    *,
    props: dict[str, Any] | None = None,
    contact: str | None = "ops@example.org",
    limit: int = 12,
) -> tuple[list[Any], Ctx]:
    s = spec(tid)
    async with httpx.AsyncClient() as http:
        ctx = Ctx(limit=limit, settings=s.settings_defaults(), http=http)
        ctx.contact_email = contact
        out = await s.func(InEntity(type_id, value, props or {}, "e1"), ctx)
    return list(out), ctx
