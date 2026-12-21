"""`rastro-sdk verify` con `machines/*.yaml` (F5-01): cuenta, carga y valida cada machine."""

import shutil
from pathlib import Path

import pytest
import yaml
from machine_samples import minimal

from rastro_sdk.cli import main
from rastro_sdk.verify import verify_package

CORE = Path(__file__).resolve().parents[4] / "plugins" / "core"
ACME = {
    "id": "acme", "version": "1.0.0", "contract": 1, "name": "Acme", "author": "Pruebas",
    "license": "MIT", "depends": [{"id": "core", "version": "^1.0"}],
}  # fmt: skip


@pytest.fixture(scope="module")
def core_copy(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("plugins") / "core"
    shutil.copytree(CORE, root, ignore=shutil.ignore_patterns("tests", "__pycache__", "machines"))
    (root / "tests").mkdir()
    return root


@pytest.fixture
def core(core_copy: Path) -> Path:
    machines = core_copy / "machines"
    shutil.rmtree(machines, ignore_errors=True)
    machines.mkdir()
    return core_copy


def acme(tmp_path: Path, machines: dict[str, str]) -> Path:
    root = tmp_path / "acme"
    (root / "tests").mkdir(parents=True)
    (root / "package.yaml").write_text(yaml.safe_dump(ACME), encoding="utf-8")
    (root / "machines").mkdir()
    for name, text in machines.items():
        (root / "machines" / name).write_text(text, encoding="utf-8")
    return root


def test_core_con_machines_vacio(core: Path, capsys: pytest.CaptureFixture[str]) -> None:
    report = verify_package(core)
    assert report.ok, report.problems
    assert report.machines == 0
    assert main(["verify", str(core)]) == 0
    assert "0 machines" in capsys.readouterr().out


def test_core_con_una_machine_de_prueba(core: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = minimal(name="prueba", transform="core.dns.domain_to_ipv4")
    (core / "machines" / "prueba.yaml").write_text(text, encoding="utf-8")
    report = verify_package(core)
    assert report.ok, report.problems
    assert report.machines == 1
    assert main(["verify", str(core)]) == 0
    assert "1 machines" in capsys.readouterr().out


def test_problemas_con_fichero_linea_y_columna(core: Path) -> None:
    (core / "machines" / "mala.yaml").write_text(minimal() + "evil: 1\n", encoding="utf-8")
    report = verify_package(core)
    assert report.problems == ["core/machines/mala.yaml:6:1: unknown_key: clave desconocida «evil»"]
    assert report.machines == 1


def test_problemas_semanticos(core: Path) -> None:
    text = minimal(transform="core.no.existe")
    (core / "machines" / "x.yaml").write_text(text, encoding="utf-8")
    [problem] = verify_package(core).problems
    assert problem.startswith("core/machines/x.yaml:5:10: unknown_transform: ")


def test_id_de_otro_paquete(core: Path) -> None:
    (core / "machines" / "x.yaml").write_text(minimal(pkg="acme"), encoding="utf-8")
    assert "id_namespace" in verify_package(core).problems[0]


def test_id_repetido(core: Path) -> None:
    text = minimal(name="igual", transform="core.dns.domain_to_ipv4")
    (core / "machines" / "a.yaml").write_text(text, encoding="utf-8")
    (core / "machines" / "b.yaml").write_text(text, encoding="utf-8")
    [problem] = verify_package(core).problems
    assert problem.startswith("core/machines/b.yaml:1:5: duplicate_id: ")
    assert "a.yaml" in problem


@pytest.mark.parametrize("name", ["x.py", "X.yaml", "x.yml", "-x.yaml", "sub/x.yaml"])
def test_ficheros_no_admitidos_en_machines(core: Path, name: str) -> None:
    path = core / "machines" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x = 1\n", encoding="utf-8")
    problems = verify_package(core).problems
    assert any("machines/" in p and "no admitido" in p for p in problems), problems


def test_ficheros_ocultos_se_ignoran(core: Path) -> None:
    (core / "machines" / ".gitkeep").write_text("", encoding="utf-8")
    assert verify_package(core).ok


def test_transform_de_otro_paquete_con_y_sin_with(tmp_path: Path) -> None:
    good = minimal(pkg="acme", name="buena", transform="core.dns.domain_to_ipv4")
    other = minimal(pkg="acme", name="otra", transform="otro.dns.lookup")
    root = acme(tmp_path, {"buena.yaml": good, "otra.yaml": other})
    with_core = verify_package(root, [CORE])
    assert with_core.machines == 2
    assert with_core.problems == [
        "acme/machines/otra.yaml:5:10: unknown_transform: transform desconocido «otro.dns.lookup»"
    ]
    alone = verify_package(root, [])
    assert any("buena.yaml" in p and "unknown_transform" in p for p in alone.problems)
    assert any("--with" in p for p in alone.problems)


def test_expresiones_con_el_parser_de_e1(core: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from rastro_sdk.machines import validate

    class Err(Exception):
        code, pos, message = "expr_syntax", 0, "mal"

    def parse(text: str) -> object:
        if text == "mal":
            raise Err
        return text

    monkeypatch.setattr(validate, "_default_parser", lambda: parse)
    text = minimal(transform="core.dns.domain_to_ipv4") + "  - filter: {where: 'mal'}\n"
    (core / "machines" / "x.yaml").write_text(text, encoding="utf-8")
    [problem] = verify_package(core).problems
    assert problem == "core/machines/x.yaml:6:22: expr_syntax: mal"
