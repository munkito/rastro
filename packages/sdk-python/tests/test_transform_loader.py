"""Carga de transforms desde `package.yaml` y su verificación de contrato (F2-01)."""

from pathlib import Path

import pytest
from test_catalog_loader import MANIFEST, base_types, make_pkg  # type: ignore[import-not-found]

from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import load_manifest
from rastro_sdk.transforms_loader import load_transforms
from rastro_sdk.verify import verify_package

GOOD = """
from rastro_sdk import transform
from ._helpers import LABEL


@transform(
    id="t.demo.a_to_b", active=False, input="rastro.A", outputs=["rastro.B"], version="1.0.0"
)
async def a_to_b(entity, ctx):
    return [ctx.entity("rastro.B", entity.value + "-b", link_label=LABEL)]
"""


def pkg_with(tmp_path: Path, files: dict[str, str], listed: list[str] | None = None) -> Path:
    manifest = {**MANIFEST, "transforms": listed if listed is not None else sorted(files)}
    root = make_pkg(tmp_path / "p", base_types(), manifest)
    (root / "tests").mkdir()
    tdir = root / "transforms"
    tdir.mkdir()
    (tdir / "__init__.py").write_text("", encoding="utf-8")
    (tdir / "_helpers.py").write_text('LABEL = "demo"\n', encoding="utf-8")
    for name, body in files.items():
        (root / name).write_text(body, encoding="utf-8")
    return root


def test_carga_los_transforms_del_manifiesto(tmp_path: Path) -> None:
    root = pkg_with(tmp_path, {"transforms/demo.py": GOOD})
    specs = load_transforms(load_manifest(root))
    assert [s.id for s in specs] == ["t.demo.a_to_b"]


def test_verify_cuenta_transforms(tmp_path: Path) -> None:
    report = verify_package(pkg_with(tmp_path, {"transforms/demo.py": GOOD}))
    assert report.ok, report.problems
    assert report.transforms == 1


def test_id_de_otro_paquete_se_rechaza(tmp_path: Path) -> None:
    body = GOOD.replace('id="t.demo', 'id="otro.demo')
    with pytest.raises(CatalogError, match=r"otro\.demo\.a_to_b"):
        load_transforms(load_manifest(pkg_with(tmp_path, {"transforms/demo.py": body})))


def test_ids_repetidos_se_rechazan(tmp_path: Path) -> None:
    files = {"transforms/demo.py": GOOD, "transforms/demo2.py": GOOD}
    with pytest.raises(CatalogError, match="repetido"):
        load_transforms(load_manifest(pkg_with(tmp_path, files)))


def test_error_de_especificacion_dice_el_fichero(tmp_path: Path) -> None:
    body = GOOD.replace(', version="1.0.0"', "")
    with pytest.raises(CatalogError, match=r"demo\.py.*version"):
        load_transforms(load_manifest(pkg_with(tmp_path, {"transforms/demo.py": body})))


@pytest.mark.parametrize("path", ["../fuera.py", "transforms/../../x.py", "/etc/passwd", "x.py"])
def test_rutas_fuera_de_transforms_no_pasan_el_manifiesto(tmp_path: Path, path: str) -> None:
    with pytest.raises(CatalogError):
        load_manifest(pkg_with(tmp_path, {}, listed=[path]))


def test_verify_comprueba_tipos_de_entrada_y_salida(tmp_path: Path) -> None:
    body = GOOD.replace('outputs=["rastro.B"]', 'outputs=["rastro.NoExiste"]')
    report = verify_package(pkg_with(tmp_path, {"transforms/demo.py": body}))
    assert any("rastro.NoExiste" in p for p in report.problems)


def test_modulo_sin_transforms_es_un_error(tmp_path: Path) -> None:
    report = verify_package(pkg_with(tmp_path, {"transforms/vacio.py": "X = 1\n"}))
    assert any("vacio.py" in p and "ningún transform" in p for p in report.problems)
