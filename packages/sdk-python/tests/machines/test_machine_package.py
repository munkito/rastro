"""Paquetes instalables con `machines/*.yaml` (F5-01, F6 · E5): se admiten, siguen sin código."""

import secrets
from pathlib import Path

import pytest
from machine_samples import minimal
from package_samples import files

from rastro_sdk.cli import main
from rastro_sdk.machines.model import MachineDef
from rastro_sdk.package_archive import (
    ALLOWED_TEXT,
    PackageError,
    PackageMachineError,
    pack,
    read_package,
)

GOOD = minimal(pkg="acme", name="huella", transform="core.dns.domain_to_ipv4").encode()


def code_of(entries: dict[str, bytes]) -> PackageError:
    with pytest.raises(PackageError) as exc:
        read_package(pack(entries))
    return exc.value


def test_zip_con_machine_aceptado() -> None:
    pkg = read_package(pack({**files(), "machines/huella.yaml": GOOD}))
    assert "machines/huella.yaml" in pkg.files
    assert isinstance(pkg.machines["machines/huella.yaml"], MachineDef)
    assert pkg.machines["machines/huella.yaml"].id == "acme.huella"
    assert "machines/*.yaml" in ALLOWED_TEXT


def test_sin_machines_el_mapa_esta_vacio() -> None:
    assert read_package(pack(files())).machines == {}


@pytest.mark.parametrize(
    "name",
    ["machines/x.py", "machines/X.yaml", "machines/x.yml", "machines/_x.yaml",
     "machines/sub/x.yaml", "machines/x.yaml.py", "machines/.x.yaml"],
)  # fmt: skip
def test_otros_ficheros_en_machines_rechazados(name: str) -> None:
    assert code_of({**files(), name: GOOD}).code == "package_file_forbidden"


def test_machine_invalida_rechaza_el_paquete_con_sus_problemas() -> None:
    bad = minimal(pkg="acme").encode() + b"evil: 1\n"
    err = code_of({**files(), "machines/a.yaml": GOOD, "machines/mala.yaml": bad})
    assert isinstance(err, PackageMachineError)
    assert err.code == "package_machine_invalid"
    assert "machines/mala.yaml:6:1: unknown_key" in err.message
    assert [p.code for p in err.problems["machines/mala.yaml"]] == ["unknown_key"]
    assert "machines/a.yaml" not in err.problems


def test_machine_con_id_de_otro_paquete() -> None:
    err = code_of({**files(), "machines/x.yaml": minimal(pkg="otro").encode()})
    assert isinstance(err, PackageMachineError)
    assert err.problems["machines/x.yaml"][0].code == "id_namespace"


def test_ids_repetidos_entre_machines() -> None:
    err = code_of({**files(), "machines/a.yaml": GOOD, "machines/b.yaml": GOOD})
    assert isinstance(err, PackageMachineError)
    assert [p.code for p in err.problems["machines/b.yaml"]] == ["duplicate_id"]


@pytest.mark.parametrize(
    "body",
    [b"a: &a 1\nb: *a\n", b"[" * 70 + b"]" * 70, b"id: \xff\n"],
)
def test_yaml_hostil_en_una_machine(body: bytes) -> None:
    err = code_of({**files(), "machines/x.yaml": body})
    assert err.code == "package_machine_invalid"


def test_machine_de_mas_de_64_kib() -> None:
    filler = b"# " + secrets.token_hex(33 * 1024).encode() + b"\n"  # no se comprime: no es bomba
    err = code_of({**files(), "machines/x.yaml": GOOD + filler})
    assert isinstance(err, PackageMachineError)
    assert err.problems["machines/x.yaml"][0].code == "too_large"


def test_build_incluye_las_machines(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    src = tmp_path / "acme"
    content = {**files(), "machines/huella.yaml": GOOD, "machines/codigo.py": b"x = 1\n"}
    for name, body in content.items():
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_bytes(body)
    out = tmp_path / "acme.zip"
    assert main(["package", "build", str(src), "-o", str(out)]) == 0
    captured = capsys.readouterr()
    assert "1 machines" in captured.out
    assert "machines/codigo.py" in captured.err  # se deja fuera, con aviso
    assert set(read_package(out.read_bytes()).machines) == {"machines/huella.yaml"}


def test_build_rechaza_una_machine_invalida(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "acme"
    for name, body in {**files(), "machines/m.yaml": b"display_name: X\n"}.items():
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_bytes(body)
    assert main(["package", "build", str(src), "-o", str(tmp_path / "a.zip")]) == 1
    assert "package_machine_invalid" in capsys.readouterr().err
