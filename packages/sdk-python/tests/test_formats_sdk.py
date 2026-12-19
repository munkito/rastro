"""Contrato de los formatos (F4a-PLAN §1.1): decoradores, carga y verificador."""

from pathlib import Path

import pytest
from test_catalog_loader import MANIFEST, base_types, make_pkg  # type: ignore[import-not-found]

from rastro_sdk.errors import CatalogError
from rastro_sdk.formats import (
    ExportGraph,
    FormatSpecError,
    ImportSource,
    ParsedEntity,
    ParsedGraph,
    Preview,
    exporter,
    importer,
)
from rastro_sdk.formats_loader import load_formats
from rastro_sdk.loader import load_manifest
from rastro_sdk.verify import verify_package

GOOD = """
from rastro_sdk.formats import ParsedEntity, ParsedGraph, Preview, exporter, importer


@importer(id="t.lines", display_name="Líneas", extensions=[".txt"], needs_mapping=True)
def lines(src):
    return ParsedGraph(entities=[ParsedEntity(str(i), "rastro.A", v)
                                 for i, v in enumerate(src.data.decode().split())])


@lines.preview
def lines_preview(src):
    return Preview(columns=["valor"])


@exporter(id="t.lines", display_name="Líneas", extension=".txt", media_type="text/plain")
def write(graph):
    return "\\n".join(e["value"] for e in graph.entities).encode()
"""


def pkg_with(tmp_path: Path, files: dict[str, str], listed: list[str] | None = None) -> Path:
    manifest = {**MANIFEST, "formats": listed if listed is not None else sorted(files)}
    root = make_pkg(tmp_path / "p", base_types(), manifest)
    (root / "tests").mkdir()
    (root / "formats").mkdir()
    for name, body in files.items():
        (root / name).write_text(body, encoding="utf-8")
    return root


def test_carga_importadores_y_exportadores(tmp_path: Path) -> None:
    imps, exps = load_formats(load_manifest(pkg_with(tmp_path, {"formats/lines.py": GOOD})))
    assert [i.id for i in imps] == ["t.lines"]
    assert [e.id for e in exps] == ["t.lines"]
    parsed = imps[0].parse(ImportSource(b"a b", "x.txt"))
    assert [e.value for e in parsed.entities] == ["a", "b"]
    assert imps[0].preview_func is not None
    graph = ExportGraph("g", "c", [{"value": "a"}], [], {}, {})
    assert exps[0].write(graph) == b"a"


def test_sin_formats_no_hay_nada(tmp_path: Path) -> None:
    root = make_pkg(tmp_path / "p", base_types(), MANIFEST)
    assert load_formats(load_manifest(root)) == ([], [])


def test_id_de_otro_paquete(tmp_path: Path) -> None:
    body = GOOD.replace(
        'id="t.lines", display_name="Líneas", extensions',
        'id="otro.lines", display_name="Líneas", extensions',
    )
    with pytest.raises(CatalogError) as exc:
        load_formats(load_manifest(pkg_with(tmp_path, {"formats/lines.py": body})))
    assert any("otro.lines" in p for p in exc.value.problems)


def test_mapeo_sin_vista_previa(tmp_path: Path) -> None:
    body = GOOD.replace("@lines.preview\n", "")
    with pytest.raises(CatalogError) as exc:
        load_formats(load_manifest(pkg_with(tmp_path, {"formats/lines.py": body})))
    assert any("vista previa" in p for p in exc.value.problems)


def test_modulo_declarado_que_no_existe(tmp_path: Path) -> None:
    root = pkg_with(tmp_path, {"formats/lines.py": GOOD}, ["formats/lines.py", "formats/nada.py"])
    with pytest.raises(CatalogError) as exc:
        load_formats(load_manifest(root))
    assert any("nada.py: no existe" in p for p in exc.value.problems)


def test_modulo_sin_formatos(tmp_path: Path) -> None:
    with pytest.raises(CatalogError) as exc:
        load_formats(load_manifest(pkg_with(tmp_path, {"formats/vacio.py": "X = 1\n"})))
    assert any("ningún importador" in p for p in exc.value.problems)


def test_verify_informa_de_los_formatos(tmp_path: Path) -> None:
    report = verify_package(pkg_with(tmp_path, {"formats/lines.py": GOOD}))
    assert report.ok, report.problems
    assert report.formats == 2
    bad = verify_package(pkg_with(tmp_path / "b", {"formats/vacio.py": "X = 1\n"}))
    assert not bad.ok


@pytest.mark.parametrize(
    ("kwargs", "field"),
    [
        ({"id": "sinpunto", "display_name": "x", "extensions": [".a"]}, "id"),
        ({"id": "t.x", "display_name": "x", "extensions": []}, "extensions"),
        ({"id": "t.x", "display_name": "x", "extensions": ".csv"}, "extensions"),
        ({"id": "t.x", "display_name": "x", "extensions": ["csv"]}, "extension"),
        ({"id": "t.x", "display_name": "", "extensions": [".a"]}, "display_name"),
    ],
)
def test_importer_invalido(kwargs: dict, field: str) -> None:  # type: ignore[type-arg]
    with pytest.raises(FormatSpecError, match=field):
        importer(**kwargs)


def test_exporter_invalido() -> None:
    with pytest.raises(FormatSpecError, match="media_type"):
        exporter(id="t.x", display_name="x", extension=".x", media_type="nada")


def test_tipos_de_datos_por_defecto() -> None:
    e = ParsedEntity("1", "rastro.A", "v")
    assert e.properties == {} and e.provenance == [] and e.x is None
    assert ParsedGraph().entities == [] and Preview().columns == []
