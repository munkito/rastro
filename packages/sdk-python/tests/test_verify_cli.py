"""`rastro-sdk verify`: informe y código de salida."""

from pathlib import Path

import pytest
from test_catalog_loader import MANIFEST, base_types, make_pkg, tp  # type: ignore[import-not-found]

from rastro_sdk.cli import main
from rastro_sdk.verify import verify_package


def test_verify_ok(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_pkg(tmp_path / "p", base_types())
    (root / "tests").mkdir()
    assert main(["verify", str(root)]) == 0
    assert "OK t 1.0.0: 4 tipos" in capsys.readouterr().out


def test_verify_requires_tests_dir(tmp_path: Path) -> None:
    report = verify_package(make_pkg(tmp_path / "p", base_types()))
    assert any("tests/" in p for p in report.problems)


def test_verify_reports_all_problems_and_exit_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = make_pkg(
        tmp_path / "p",
        [*base_types(), tp("rastro.Z", category="x"), tp("rastro.Y", "rastro.Falta")],
    )
    (root / "tests").mkdir()
    assert main(["verify", str(root)]) == 1
    err = capsys.readouterr().err
    assert err.count("ERROR") >= 2


def test_verify_with_dependency_package(tmp_path: Path) -> None:
    core = make_pkg(tmp_path / "core", base_types())
    ext_manifest = {**MANIFEST, "id": "ext", "depends": [{"id": "t", "version": "^1.0"}]}
    ext = make_pkg(tmp_path / "ext", [tp("ext.Thing", "rastro.A")], ext_manifest)
    (ext / "tests").mkdir()
    assert not verify_package(ext).ok  # sin --with no se resuelve la dependencia ni el base
    report = verify_package(ext, [core])
    assert report.ok, report.problems
    assert report.types == 1


def test_verify_file_size(tmp_path: Path) -> None:
    root = make_pkg(tmp_path / "p", base_types())
    (root / "tests").mkdir()
    (root / "big.py").write_text("x = 1\n" * 600, encoding="utf-8")
    assert any("big.py: 600 líneas" in p for p in verify_package(root).problems)


def test_verify_missing_path(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["verify", str(tmp_path / "no")]) == 1
    assert "package.yaml" in capsys.readouterr().err
