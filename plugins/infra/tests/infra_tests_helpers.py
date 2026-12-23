"""Ayudas compartidas de las pruebas del paquete `infra`.

Van aquí y no en `conftest.py`: `from conftest import …` choca con otros `conftest.py` del
repositorio cuando pytest recoge todas las carpetas en una sola sesión (la CI).
"""

import importlib.util
from collections.abc import Iterable
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx

from rastro_sdk import InEntity, OutEntity, TransformSpec
from rastro_sdk.datasets import DatasetRecordIn
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
_SPECS: dict[str, TransformSpec] = {}


def spec(tid: str) -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


def load_module(rel: str) -> ModuleType:
    """Importa un módulo del paquete por ruta (sin imports relativos): `datasets/tor.py`."""
    path = PKG / rel
    found = importlib.util.spec_from_file_location(f"infra_under_test_{path.stem}", path)
    assert found is not None and found.loader is not None
    mod = importlib.util.module_from_spec(found)
    found.loader.exec_module(mod)
    return mod


async def run_raw(
    tid: str,
    type_id: str,
    value: str,
    *,
    limit: int = 12,
    tor: Iterable[str] | None = None,
    api_key: str | None = None,
    **settings: Any,
) -> tuple[list[OutEntity], FakeContext]:
    """Ejecuta el transform; `tor` carga el conjunto `infra.tor_exits` con esas IP."""
    s = spec(tid)
    async with httpx.AsyncClient(follow_redirects=True) as http:
        ctx = FakeContext(
            limit=limit,
            settings={**s.settings_defaults(), **settings},
            api_key=api_key,
            http=http,
        )
        ctx.datasets.allowed = set(s.datasets)
        if tor is not None:
            ctx.datasets.load("infra.tor_exits", [DatasetRecordIn(key=ip, name=ip) for ip in tor])
        out = await s.func(InEntity(type_id, value, {}, "e1"), ctx)
    return list(out), ctx


async def run(
    tid: str, type_id: str, value: str, **kw: Any
) -> tuple[list[tuple[str, str, str]], FakeContext]:
    """Como `run_raw`, con (tipo, valor, etiqueta del enlace) de cada resultado."""
    out, ctx = await run_raw(tid, type_id, value, **kw)
    return [(r.type_id, r.value, r.link_label) for r in out], ctx
