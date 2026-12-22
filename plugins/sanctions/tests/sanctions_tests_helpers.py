"""Ayudas compartidas de las pruebas del paquete `sanctions` (no `conftest.py`: ver `infra`)."""

import importlib
from collections.abc import Iterable
from pathlib import Path
from types import ModuleType
from typing import Any

from rastro_sdk import InEntity, OutEntity, TransformSpec
from rastro_sdk.datasets import DatasetRecordIn
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import _mount, load_transforms

PKG = Path(__file__).resolve().parents[1]
FIXTURES = PKG / "tests" / "fixtures"
BASE = "rastro_plugin_sanctions"
IDS = ("sanctions.eu_fsf", "sanctions.ofac_sdn", "sanctions.ofac_cons", "sanctions.un_sc")
PARSERS = {
    "sanctions.eu_fsf": ("eu_fsf", "eu_fsf.xml"),
    "sanctions.ofac_sdn": ("ofac", "ofac_sdn.xml"),
    "sanctions.ofac_cons": ("ofac", "ofac_cons.xml"),
    "sanctions.un_sc": ("un_sc", "un_sc.xml"),
}
_SPECS: dict[str, TransformSpec] = {}


def dataset_module(name: str) -> ModuleType:
    _mount(load_manifest(PKG), BASE, "datasets")
    return importlib.import_module(f"{BASE}.datasets.{name}")


def spec(tid: str) -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


def parse_file(dataset_id: str, path: Path | None = None) -> list[DatasetRecordIn]:
    module, fixture = PARSERS[dataset_id]
    path = path or FIXTURES / fixture
    return list(dataset_module(module).parse({"https://x.example/f": path}, {}, None))


def loaded_ctx(only: Iterable[str] = IDS, **settings: Any) -> FakeContext:
    """Contexto con los conjuntos `only` cargados desde los ficheros de ejemplo."""
    ctx = FakeContext(limit=50, settings=settings)
    ctx.datasets.allowed = set(IDS)
    for dataset_id in only:
        ctx.datasets.load(dataset_id, parse_file(dataset_id))
    return ctx


async def run_with(tid: str, type_id: str, value: str, ctx: FakeContext) -> list[OutEntity]:
    s = spec(tid)
    ctx.settings = {**s.settings_defaults(), **ctx.settings}
    return list(await s.func(InEntity(type_id, value, {}, "e1"), ctx))
