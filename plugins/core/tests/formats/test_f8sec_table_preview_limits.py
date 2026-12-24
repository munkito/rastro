"""Escaneo de F8 (F33): la vista previa de un XLSX descomprime como mucho 64 MiB, como la de
mtgx, no los 200 MiB del análisis completo en el worker."""

import contextlib
from typing import Any

import pytest
from fmt_helpers import importer, src

from rastro_sdk.safe_io import Table


def test_la_vista_previa_xlsx_usa_limites_de_vista_previa(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = importer("core.table")
    assert spec.preview_func is not None
    glb = spec.preview_func.__globals__  # el módulo del paquete, cargado por su ruta
    seen: list[Any] = []

    def fake(data: bytes, limits: Any, **kw: Any) -> Table:
        seen.append(limits)
        return Table([["a"]])

    monkeypatch.setitem(glb, "read_xlsx", fake)
    spec.preview_func(src(b"x", "a.xlsx"))
    with contextlib.suppress(Exception):  # solo importa con qué límites se leyó
        spec.parse(src(b"x", "a.xlsx", mapping={"columns": [], "links": []}))
    assert seen[0].zip_max_total <= 64 * 1024 * 1024
    assert seen[1].zip_max_total == 200 * 1024 * 1024  # el análisis completo, como antes
