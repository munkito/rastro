"""Zips hostiles por la API: se rechazan con su código y no se instala nada (F6 · E5)."""

import io
import zipfile

import pytest

from rastro_api.settings import get_settings
from rastro_sdk.package_archive import pack
from tests.conftest import Client
from tests.package_fixtures import ICON, files, upload, zip_of


def raw_zip(entries: dict[str, bytes], *, stored: bool = False) -> bytes:
    buf = io.BytesIO()
    mode = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(buf, "w", mode) as z:
        for name, body in entries.items():
            z.writestr(name, body)
    return buf.getvalue()


def with_entry(info: zipfile.ZipInfo, body: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files().items():
            z.writestr(name, data)
        z.writestr(info, body)
    return buf.getvalue()


def symlink() -> bytes:
    info = zipfile.ZipInfo("icons/enlace.svg")
    info.external_attr = 0o120777 << 16
    return with_entry(info, b"/etc/passwd")


def duplicate() -> bytes:
    with pytest.warns(UserWarning):
        return with_entry(zipfile.ZipInfo("icons/widget.svg"), ICON)


def cp437_name() -> bytes:
    """Nombre con un byte no ASCII y sin la marca UTF-8 (se lee como cp437)."""
    return with_entry(zipfile.ZipInfo("icons/cafXY.svg"), ICON).replace(b"cafXY", b"caf\x82Y")


HOSTILE = {
    "traversal": (lambda: raw_zip({**files(), "../../etc/cron.d/x": b"x"}), {"zip_path"}),
    "absoluta": (lambda: raw_zip({**files(), "/etc/passwd": b"x"}), {"zip_path"}),
    "enlace": (symlink, {"zip_link"}),
    "bomba": (lambda: raw_zip({**files(), "README.md": b"\0" * (8 << 20)}), {"zip_bomb"}),
    "muchos": (
        lambda: raw_zip({**files(), **{f"icons/i{n}.svg": ICON for n in range(250)}}, stored=True),
        {"zip_too_many"},
    ),
    "python": (
        lambda: pack({**files(), "entities/x.py": b"import os"}),
        {"package_file_forbidden"},
    ),
    "python_raiz": (lambda: pack({**files(), "setup.py": b"x"}), {"package_file_forbidden"}),
    "anidado": (
        lambda: pack({**files(), "entities/b.yaml": raw_zip({"a": b"b"})}),
        {"package_nested_archive"},
    ),
    "zip_dentro": (
        lambda: pack({**files(), "otro.zip": raw_zip({"a": b"b"})}),
        {"package_file_forbidden"},
    ),
    "repetido": (duplicate, {"zip_duplicate"}),
    "no_utf8": (cp437_name, {"package_name_encoding"}),
    "svg_script": (
        lambda: pack({**files(), "icons/widget.svg": b"<svg><script>alert(1)</script></svg>"}),
        {"package_svg"},
    ),
    "svg_externo": (
        lambda: pack(
            {
                **files(),
                "icons/widget.svg": b'<svg xmlns="http://www.w3.org/2000/svg"><use href="http://e.x/a#b"/></svg>',
            }
        ),
        {"package_svg"},
    ),
    "svg_foreign": (
        lambda: pack(
            {**files(), "icons/widget.svg": b"<svg><foreignObject><iframe/></foreignObject></svg>"}
        ),
        {"package_svg"},
    ),
    "no_zip": (lambda: b"%PDF-1.4 hola", {"zip_invalid"}),
    "codigo_en_manifiesto": (lambda: zip_of(transforms=["transforms/a.py"]), {"package_has_code"}),
}


@pytest.mark.parametrize("name", sorted(HOSTILE))
async def test_zip_hostil_se_rechaza(admin: Client, name: str) -> None:
    build, codes = HOSTILE[name]
    r = await upload(admin, build(), accept_terms=True)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] in codes, r.text
    listed = (await admin.get("/api/admin/packages")).json()["packages"]
    assert [p["id"] for p in listed if p["source"] != "builtin"] == []  # solo los de plugins/


async def test_demasiado_grande_413(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "package_max_bytes", 1024)
    big = raw_zip({**files(), "README.md": bytes(range(256)) * 64}, stored=True)
    r = await upload(admin, big)
    assert r.status_code == 413, r.text
    assert r.json()["detail"] == "package_too_large"


async def test_cuerpo_enorme_se_corta_sin_leerlo_entero(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "package_max_bytes", 1024)
    r = await upload(admin, b"x" * (2 << 20))
    assert r.status_code == 413
