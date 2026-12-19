"""Contrato de los informes (F4b-PLAN §1.2): decorador, datos, carga y verificador."""

from pathlib import Path

import pytest
from test_catalog_loader import MANIFEST, base_types, make_pkg  # type: ignore[import-not-found]

from rastro_sdk.errors import CatalogError
from rastro_sdk.formats import ExportGraph
from rastro_sdk.loader import load_manifest
from rastro_sdk.reports import (
    CLASSIFICATIONS,
    MAX_REPORT_ENTITIES,
    ReportData,
    ReportSpecError,
    clean_text,
    report_writer,
)
from rastro_sdk.reports_loader import load_reports
from rastro_sdk.verify import verify_package

GOOD = """
from rastro_sdk.reports import report_writer


@report_writer(id="t.txt", display_name="Texto", extension=".txt", media_type="text/plain")
def write(report):
    return (report.case["name"] + ":" + str(len(report.graph.entities))).encode()
"""


def graph() -> ExportGraph:
    return ExportGraph("g", "Caso", [{"id": "1", "value": "a"}], [], {}, {})


def data(**kw: object) -> ReportData:
    base: dict[str, object] = {
        "case": {"name": "Caso", "purpose": "p", "legal_basis": "b"},
        "graph": graph(),
        "author": "ana",
        "generated_at": "2026-12-19T20:00:00+00:00",
    }
    return ReportData(**{**base, **kw})  # type: ignore[arg-type]


def pkg_with(tmp_path: Path, files: dict[str, str], listed: list[str] | None = None) -> Path:
    manifest = {**MANIFEST, "reports": listed if listed is not None else sorted(files)}
    root = make_pkg(tmp_path / "p", base_types(), manifest)
    (root / "tests").mkdir()
    (root / "reports").mkdir()
    for name, body in files.items():
        (root / name).write_text(body, encoding="utf-8")
    return root


def test_valores_por_defecto() -> None:
    d = data()
    assert d.classification == "confidential"
    assert d.lang == "es" and d.scope == "graph" and d.image_png is None
    assert CLASSIFICATIONS == ("none", "internal", "confidential")
    assert MAX_REPORT_ENTITIES == 2000


@pytest.mark.parametrize(
    ("kw", "field"),
    [
        ({"classification": "secreto"}, "classification"),
        ({"lang": "fr"}, "lang"),
        ({"scope": "todo"}, "scope"),
    ],
)
def test_datos_invalidos(kw: dict, field: str) -> None:  # type: ignore[type-arg]
    with pytest.raises(ReportSpecError, match=field):
        data(**kw)


def test_carga_y_escribe(tmp_path: Path) -> None:
    [spec] = load_reports(load_manifest(pkg_with(tmp_path, {"reports/txt.py": GOOD})))
    assert (spec.id, spec.extension, spec.media_type) == ("t.txt", ".txt", "text/plain")
    assert spec.write(data()) == b"Caso:1"


def test_sin_reports_no_hay_nada(tmp_path: Path) -> None:
    assert load_reports(load_manifest(make_pkg(tmp_path / "p", base_types(), MANIFEST))) == []


def test_id_de_otro_paquete(tmp_path: Path) -> None:
    body = GOOD.replace('id="t.txt"', 'id="otro.txt"')
    with pytest.raises(CatalogError) as exc:
        load_reports(load_manifest(pkg_with(tmp_path, {"reports/txt.py": body})))
    assert any("otro.txt" in p for p in exc.value.problems)


def test_repetido(tmp_path: Path) -> None:
    files = {"reports/a.py": GOOD, "reports/b.py": GOOD}
    with pytest.raises(CatalogError) as exc:
        load_reports(load_manifest(pkg_with(tmp_path, files)))
    assert any("repetido" in p for p in exc.value.problems)


def test_modulo_que_no_existe_o_vacio(tmp_path: Path) -> None:
    root = pkg_with(
        tmp_path, {"reports/vacio.py": "X = 1\n"}, ["reports/vacio.py", "reports/no.py"]
    )
    with pytest.raises(CatalogError) as exc:
        load_reports(load_manifest(root))
    text = " ".join(exc.value.problems)
    assert "no.py: no existe" in text and "ningún informe" in text


def test_verify_cuenta_los_informes(tmp_path: Path) -> None:
    report = verify_package(pkg_with(tmp_path, {"reports/txt.py": GOOD}))
    assert report.ok, report.problems
    assert report.reports == 1
    assert not verify_package(pkg_with(tmp_path / "b", {"reports/v.py": "X = 1\n"})).ok


@pytest.mark.parametrize(
    ("kwargs", "field"),
    [
        ({"id": "sinpunto"}, "id"),
        ({"extension": "pdf"}, "extension"),
        ({"media_type": "nada"}, "media_type"),
        ({"display_name": ""}, "display_name"),
    ],
)
def test_report_writer_invalido(kwargs: dict, field: str) -> None:  # type: ignore[type-arg]
    base = {"id": "t.x", "display_name": "x", "extension": ".pdf", "media_type": "application/pdf"}
    with pytest.raises(ReportSpecError, match=field):
        report_writer(**{**base, **kwargs})


def test_clean_text_quita_controles_y_recorta() -> None:
    assert clean_text("a\x00b\x1bc\x7fd") == "abcd"
    assert clean_text("línea\n\tsigue") == "línea\n\tsigue"
    assert clean_text("x" * 10, limit=4) == "xxx…"
    assert clean_text(None) == ""
    assert clean_text(12.5) == "12.5"


def test_clean_text_quita_no_caracteres_xml() -> None:
    assert clean_text("a\ufffeb\uffffc\ud800d\udfffe") == "abcde"
    assert clean_text("ñ€😀") == "ñ€😀"
