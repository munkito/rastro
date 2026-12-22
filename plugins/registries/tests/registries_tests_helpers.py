"""Ayudas compartidas de las pruebas del paquete `registries`.

Van aquí y no en `conftest.py` (ver la nota de `core_tests_helpers.py`). Los módulos de `datasets/`
se importan como `rastro_plugin_registries.datasets.<módulo>`, igual que hace el verificador.
"""

import importlib
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx

from rastro_sdk import InEntity, TransformSpec
from rastro_sdk.datasets import DatasetRecordIn
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import _mount, load_transforms

PKG = Path(__file__).resolve().parents[1]
FIXTURES = PKG / "tests" / "fixtures"
BASE = "rastro_plugin_registries"
_SPECS: dict[str, TransformSpec] = {}


def dataset_module(name: str) -> ModuleType:
    """Importa `datasets/<name>.py` del paquete (con sus imports relativos)."""
    _mount(load_manifest(PKG), BASE, "datasets")
    return importlib.import_module(f"{BASE}.datasets.{name}")


def transforms_module(name: str) -> ModuleType:
    """Importa `transforms/<name>.py` del paquete (para probar sus funciones puras)."""
    _mount(load_manifest(PKG), BASE, "transforms")
    return importlib.import_module(f"{BASE}.transforms.{name}")


def spec(tid: str) -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


def load_json(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


async def run(
    tid: str,
    type_id: str,
    value: str,
    *,
    properties: dict[str, Any] | None = None,
    limit: int = 12,
    datasets: dict[str, list[DatasetRecordIn]] | None = None,
    **settings: Any,
) -> tuple[list[Any], FakeContext]:
    """Ejecuta el transform con httpx real (las peticiones las graba respx) y conjuntos falsos."""
    s = spec(tid)
    async with httpx.AsyncClient(follow_redirects=True) as http:
        ctx = FakeContext(limit=limit, settings={**s.settings_defaults(), **settings}, http=http)
        ctx.datasets.allowed = set(s.datasets)
        for dataset_id, records in (datasets or {}).items():
            ctx.datasets.load(dataset_id, records)
        out = await s.func(InEntity(type_id, value, properties or {}, "e1"), ctx)
    return list(out), ctx


def triples(out: list[Any]) -> list[tuple[str, str, str]]:
    return [(r.type_id, r.value, r.link_label) for r in out]
