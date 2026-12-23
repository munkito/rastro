"""Ayudas compartidas de las pruebas del paquete `webtech` (no `conftest.py`: ver `infra`).

Las huellas de las pruebas (`fixtures/`) son inventadas: no se copian las de webappanalyzer.
"""

import importlib
from collections.abc import Mapping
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
BASE = "rastro_plugin_webtech"
GH = "https://raw.githubusercontent.com/enthec/webappanalyzer/main/src"
WAPP = "webtech.wappalyzer.website"
BUILTWITH = "webtech.builtwith.domain"
DS = "webtech.fingerprints"
DS_RZ = "webtech.fingerprints_rz"
SITE = "https://ejemplo.example"
_SPECS: dict[str, TransformSpec] = {}


def module(folder: str, name: str) -> ModuleType:
    _mount(load_manifest(PKG), BASE, folder)
    return importlib.import_module(f"{BASE}.{folder}.{name}")


def spec(tid: str) -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


def parse(files: Mapping[str, Path]) -> list[DatasetRecordIn]:
    return list(module("datasets", "fingerprints").parse(dict(files), {}, None))


def first_files() -> dict[str, Path]:
    return {
        f"{GH}/technologies/a.json": FIXTURES / "technologies_a.json",
        f"{GH}/categories.json": FIXTURES / "categories.json",
    }


def second_files() -> dict[str, Path]:
    return {f"{GH}/technologies/p.json": FIXTURES / "technologies_p.json"}


def transform_globals(name: str) -> dict[str, Any]:
    """Globales del módulo auxiliar `name` tal como lo ve el transform cargado."""
    funcs = {"load": "_fingerprints", "detect": "_match", "fetch_page": "_fetch"}
    for fname, mod in funcs.items():
        if mod == name:
            return spec(WAPP).func.__globals__[fname].__globals__  # type: ignore[no-any-return]
    raise KeyError(name)


def clear_cache() -> None:
    transform_globals("_fingerprints")["_cache"].clear()


def loaded_ctx(http: Any, *, second: bool = True, limit: int = 50, **kw: Any) -> FakeContext:
    clear_cache()
    ctx = FakeContext(limit=limit, http=http, **kw)
    ctx.datasets.allowed = {DS, DS_RZ}
    ctx.datasets.load(DS, parse(first_files()))
    if second:
        ctx.datasets.load(DS_RZ, parse(second_files()))
    return ctx


async def run_wapp(
    value: str = "ejemplo.example",
    type_id: str = "rastro.Website",
    *,
    ctx: FakeContext | None = None,
    second: bool = True,
) -> tuple[list[Any], FakeContext]:
    async with httpx.AsyncClient() as http:
        if ctx is None:
            ctx = loaded_ctx(http, second=second)
        else:
            ctx.http = http
        out = await spec(WAPP).func(InEntity(type_id, value, {}, "e1"), ctx)
    return list(out), ctx


async def run_builtwith(
    value: str = "ejemplo.example",
    *,
    key: str | None = "test-key-123",
    limit: int = 50,
    type_id: str = "rastro.Domain",
) -> tuple[list[Any], FakeContext]:
    s = spec(BUILTWITH)
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=limit, http=http, api_key=key, settings=s.settings_defaults())
        out = await s.func(InEntity(type_id, value, {}, "e1"), ctx)
    return list(out), ctx


def by_name(out: list[Any]) -> dict[str, Any]:
    return {e.properties["name"]: e for e in out}
