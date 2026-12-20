"""F6 sec: topes de un paquete (nº de tipos, profundidad de herencia, tamaño y forma del YAML)."""

import copy
from pathlib import Path

import pytest
import yaml
from package_samples import WIDGET, files

from rastro_sdk import package_archive
from rastro_sdk.catalog_build import MAX_INHERITANCE_DEPTH, RawType, build_catalog
from rastro_sdk.errors import CatalogError
from rastro_sdk.package_archive import (
    MAX_TYPES,
    MAX_YAML_BYTES,
    PackageError,
    load_yaml,
    pack,
    read_package,
)


def code_of(data: bytes) -> str:
    with pytest.raises(PackageError) as exc:
        read_package(data)
    return exc.value.code


def _pkg(n: int, per_file: int = 100) -> bytes:
    """Un paquete con `n` tipos mínimos repartidos en ficheros (cada YAML tiene su tope)."""
    entries = files(types=[{**WIDGET, "id": "acme.T0"}])
    del entries["entities/acme.yaml"]
    for k in range(0, n, per_file):
        chunk = [
            {**copy.deepcopy(WIDGET), "id": f"acme.T{i}"} for i in range(k, min(n, k + per_file))
        ]
        entries[f"entities/f{k // per_file}.yaml"] = yaml.safe_dump(chunk).encode()
    return pack(entries)


def test_f6sec_f21_demasiados_tipos_se_rechaza() -> None:
    assert code_of(_pkg(MAX_TYPES + 1)) == "package_too_many_types"


def test_f6sec_f21_en_el_tope_se_lee() -> None:
    assert len(read_package(_pkg(MAX_TYPES)).types) == MAX_TYPES


def _chain(n: int) -> list[RawType]:
    out = [RawType({**WIDGET, "id": "acme.T0", "base": None}, "acme", Path("."), "t")]
    out += [
        RawType({**WIDGET, "id": f"acme.T{i}", "base": f"acme.T{i - 1}"}, "acme", Path("."), "t")
        for i in range(1, n)
    ]
    return out


def test_f6sec_f21_herencia_demasiado_profunda_se_rechaza() -> None:
    with pytest.raises(CatalogError) as exc:
        build_catalog(_chain(MAX_INHERITANCE_DEPTH + 3), strict_root=False)
    assert any("profundidad" in p for p in exc.value.problems)


def test_f6sec_f21_en_el_tope_de_profundidad_no_se_queja() -> None:
    with pytest.raises(CatalogError) as exc:  # falla por los iconos (no hay), no por la herencia
        build_catalog(_chain(MAX_INHERITANCE_DEPTH + 1), strict_root=False)
    assert not any("profundidad" in p for p in exc.value.problems)


def test_f6sec_f51_yaml_por_encima_del_tope_se_rechaza() -> None:
    big = b"# " + b"x" * MAX_YAML_BYTES + b"\n[]\n"
    with pytest.raises(PackageError) as exc:
        load_yaml("entities/a.yaml", big)
    assert exc.value.code == "package_yaml"


def test_f6sec_f51_usa_el_cargador_en_c_si_existe() -> None:
    if not yaml.__with_libyaml__:
        pytest.skip("PyYAML sin libyaml")
    assert issubclass(package_archive.YAML_LOADER, yaml.CSafeLoader)


@pytest.mark.parametrize(
    "text",
    [b'a: &a ["x"]\nb: *a\n', b"a: &a 1\nb: [*a]\n"],
)
def test_f6sec_f51_alias_rechazado_con_el_cargador_en_c(text: bytes) -> None:
    with pytest.raises(PackageError) as exc:
        load_yaml("x.yaml", text)
    assert exc.value.code == "package_yaml"


def test_f6sec_f51_anidamiento_profundo_rechazado_sin_recursion() -> None:
    with pytest.raises(PackageError) as exc:
        load_yaml("x.yaml", b"[" * 5000 + b"]" * 5000)
    assert exc.value.code == "package_yaml"
