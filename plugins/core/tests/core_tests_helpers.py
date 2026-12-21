"""Ayudas compartidas de las pruebas del paquete `core`.

Van aquí y no en `conftest.py`: `from conftest import …` choca con otros `conftest.py` del
repositorio cuando pytest recoge todas las carpetas en una sola sesión (la CI).
"""

from collections.abc import Awaitable, Callable
from pathlib import Path

from rastro_sdk import TransformSpec
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
_SPECS: dict[str, TransformSpec] = {}


def spec(tid: str) -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


Run = Callable[..., Awaitable[tuple[list[tuple[str, str, str]], FakeContext]]]
