"""Pasada dirigida de F8: las carpetas temporales de importaciones (`rastro-import-*`) y de
conjuntos de datos (`rastro-ds-*`) que dejó un worker muerto a mitad se borran en la siguiente
importación o descarga, pasado un plazo; las recientes (de un trabajo en curso) no se tocan."""

import os
import time
from pathlib import Path

import pytest

from rastro_api.core import tmpsweep
from rastro_api.core.imports import parse_run


def _old(path: Path, age: float) -> None:
    when = time.time() - age
    for p in [*path.rglob("*"), path]:
        os.utime(p, (when, when), follow_symlinks=False)


def _dir(root: Path, name: str, age: float) -> Path:
    d = root / name
    d.mkdir()
    (d / "parsed.jsonl").write_text('{"k":"e","value":"Juana"}\n')
    _old(d, age)
    return d


def test_borra_solo_lo_viejo_con_su_prefijo(tmp_path: Path) -> None:
    viejo = _dir(tmp_path, "rastro-import-abc", 7 * 3600)
    nuevo = _dir(tmp_path, "rastro-import-def", 60)
    ajeno = _dir(tmp_path, "otra-cosa", 7 * 3600)
    assert tmpsweep.sweep(str(tmp_path), "rastro-import-", 6 * 3600) == 1
    assert not viejo.exists() and nuevo.exists() and ajeno.exists()


def test_una_carpeta_vieja_con_un_fichero_reciente_sigue(tmp_path: Path) -> None:
    d = _dir(tmp_path, "rastro-ds-x", 7 * 3600)
    (d / "parsed.jsonl").write_text("aún escribiendo")  # una descarga larga en curso
    assert tmpsweep.sweep(str(tmp_path), "rastro-ds-", 6 * 3600) == 0
    assert d.exists()


def test_sin_carpeta_o_con_enlaces_no_falla_ni_sigue_enlaces(tmp_path: Path) -> None:
    assert tmpsweep.sweep(None, "rastro-import-", 1) == 0
    assert tmpsweep.sweep(str(tmp_path / "no"), "rastro-import-", 1) == 0
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    (fuera / "f").write_text("x")
    root = tmp_path / "root"
    root.mkdir()
    (root / "rastro-import-link").symlink_to(fuera)
    _old(fuera, 7 * 3600)
    assert tmpsweep.sweep(str(root), "rastro-import-", 3600) == 0
    assert (fuera / "f").exists()


async def test_la_importacion_barre_los_restos_al_empezar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _dir(tmp_path, "rastro-import-muerto", parse_run.STALE_TMP_SECONDS + 60)

    async def boom(*a: object, **kw: object) -> Path:
        raise parse_run.ParseKilled("x")

    monkeypatch.setattr(parse_run, "_spawn", boom)
    with pytest.raises(parse_run.ParseKilled):
        await parse_run.parse_isolated(
            plugins_dir=tmp_path, format_id="f", data=b"", filename="x", mapping=None,
            options={}, timeout=1, mem_mb=64, max_output_bytes=1, tmp_dir=str(tmp_path),
        )  # fmt: skip
    assert not [n for n in os.listdir(tmp_path) if n.startswith("rastro-import-")]
