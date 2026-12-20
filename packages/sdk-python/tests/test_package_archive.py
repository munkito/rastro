"""Paquete instalable (F6 · E5): solo declarativo, con los topes de `safe_io`."""

import zipfile

import pytest
import yaml
from package_samples import ICON, files, raw_zip, with_info

from rastro_sdk.package_archive import (
    MAX_PACKAGE_BYTES,
    PackageError,
    pack,
    read_package,
)


def code_of(data: bytes) -> str:
    with pytest.raises(PackageError) as exc:
        read_package(data)
    return exc.value.code


def test_paquete_valido_se_lee() -> None:
    pkg = read_package(pack(files()))
    assert pkg.id == "acme"
    assert pkg.version == "1.0.0"
    assert set(pkg.files) == {"package.yaml", "entities/acme.yaml", "icons/widget.svg"}
    assert [t["id"] for t in pkg.types] == ["acme.Widget"]


def test_pack_es_determinista() -> None:
    assert pack(files()) == pack(files())


def test_carpeta_raiz_unica_se_quita() -> None:
    nested = {f"acme-1.0.0/{k}": v for k, v in files().items()}
    pkg = read_package(raw_zip(nested))
    assert "package.yaml" in pkg.files


def test_readme_y_licencias_se_admiten() -> None:
    extra = {**files(), "README.md": b"# Hola", "LICENSE": b"MIT", "icons/LICENSE-x.txt": b"ISC"}
    assert "README.md" in read_package(pack(extra)).files


@pytest.mark.parametrize(
    "name",
    [
        "transforms/x.py",
        "x.py",
        "entities/hook.py",
        "icons/a.png",
        "setup.cfg",
        "entities/sub/a.yaml",
        "icons/A.svg",
        "run.sh",
        "inner.zip",
        "entities/a.yml",
    ],
)
def test_ficheros_no_declarativos_se_rechazan(name: str) -> None:
    assert code_of(raw_zip({**files(), name: b"print(1)"})) == "package_file_forbidden"


def test_zip_anidado_disfrazado_de_yaml() -> None:
    inner = raw_zip({"a.txt": b"x"})
    assert code_of(raw_zip({**files(), "entities/b.yaml": inner})) == "package_nested_archive"


def test_ruta_que_sale_de_la_carpeta() -> None:
    assert code_of(raw_zip({**files(), "../evil.yaml": b"x"})) == "zip_path"


def test_ruta_absoluta() -> None:
    assert code_of(raw_zip({**files(), "/etc/evil.yaml": b"x"})) == "zip_path"


def test_ruta_de_windows() -> None:
    assert code_of(raw_zip({**files(), "C:/evil.yaml": b"x"})) == "zip_path"


def test_enlace_simbolico() -> None:
    info = zipfile.ZipInfo("icons/link.svg")
    info.external_attr = 0o120777 << 16
    assert code_of(with_info(files(), info, b"/etc/passwd")) == "zip_link"


def test_bomba_por_proporcion() -> None:
    bomb = {**files(), "README.md": b"0" * (4 * 1024 * 1024)}
    assert code_of(raw_zip(bomb)) == "zip_bomb"


def test_demasiados_ficheros() -> None:
    many = {**files(), **{f"icons/i{n}.svg": ICON for n in range(300)}}
    assert code_of(raw_zip(many, compression=zipfile.ZIP_STORED)) == "zip_too_many"


def test_demasiado_grande() -> None:
    with pytest.raises(PackageError) as exc:
        read_package(b"x" * (MAX_PACKAGE_BYTES + 1))
    assert exc.value.code == "package_too_large"


def test_no_es_zip() -> None:
    assert code_of(b"no soy un zip") == "zip_invalid"


def test_nombres_repetidos() -> None:
    info = zipfile.ZipInfo("icons/widget.svg")
    assert code_of(with_info(files(), info, ICON)) == "zip_duplicate"


def test_nombre_no_utf8() -> None:
    info = zipfile.ZipInfo("icons/cafXY.svg")  # sin la marca UTF-8: se lee como cp437
    data = with_info(files(), info, ICON).replace(b"cafXY", b"caf\x82Y")
    assert code_of(data) == "package_name_encoding"


def test_nombre_con_nul() -> None:
    # zipfile corta el nombre en el NUL al escribirlo: queda «icons/a», que tampoco vale
    assert code_of(raw_zip({**files(), "icons/a\x00.svg": ICON})) in (
        "zip_path",
        "package_file_forbidden",
    )


@pytest.mark.parametrize(
    "svg",
    [
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><image href="https://x.example/a.png"/></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject><p>x</p></foreignObject></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><rect style="fill:url(http://x.example/a)"/></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><style>@import "http://x.example/a.css";</style></svg>',
        b'<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg">&a;</svg>',
        "<svg xmlns='http://www.w3.org/2000/svg'/>".encode("utf-16"),
        b"<html/>",
    ],
)
def test_svg_hostil(svg: bytes) -> None:
    assert code_of(pack({**files(), "icons/widget.svg": svg})) == "package_svg"


def test_yaml_con_alias_se_rechaza() -> None:
    bomb = b'a: &a ["x","x"]\nb: &b [*a,*a]\nc: [*b,*b]\n'
    assert code_of(pack({**files(), "entities/acme.yaml": bomb})) == "package_yaml"


def test_yaml_muy_anidado_se_rechaza() -> None:
    deep = b"[" * 20000 + b"]" * 20000
    stored = raw_zip({**files(), "entities/acme.yaml": deep}, compression=zipfile.ZIP_STORED)
    assert code_of(stored) == "package_yaml"


def test_yaml_no_utf8() -> None:
    assert code_of(pack({**files(), "entities/acme.yaml": b"- \xff\xfe"})) == "package_yaml"


def test_entidades_deben_ser_lista() -> None:
    assert code_of(pack({**files(), "entities/acme.yaml": b"id: x"})) == "package_yaml"


def test_falta_el_manifiesto() -> None:
    f = files()
    del f["package.yaml"]
    assert code_of(pack(f)) == "package_manifest"


def test_manifiesto_invalido() -> None:
    assert code_of(pack({**files(), "package.yaml": b"id: 1"})) == "package_manifest"


@pytest.mark.parametrize("key", ["transforms", "formats", "reports"])
def test_manifiesto_con_codigo(key: str) -> None:
    data = yaml.safe_dump({**yaml.safe_load(files()["package.yaml"]), key: [f"{key}/a.py"]})
    assert code_of(pack({**files(), "package.yaml": data.encode()})) == "package_has_code"


def test_servidor_con_token_se_rechaza() -> None:
    srv = {"name": "acme_x", "kind": "rastro", "url": "https://x.example", "token": "secreto"}
    assert code_of(pack(files(remote_servers=[srv]))) == "package_manifest"
