"""Soporte de las pruebas adversariales de paquetes instalables (F6 · E5): zips, firmas, helpers."""
# ruff: noqa: E501

import base64
import hashlib
import io
import random
import re
import struct
import zipfile
import zlib
from typing import Any

import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from tests.conftest import Client

MIB = 1024 * 1024
SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/></svg>'


def entity(pkg: str, name: str = "Widget", **over: Any) -> dict[str, Any]:
    e: dict[str, Any] = {
        "id": f"{pkg}.{name}",
        "display_name": name,
        "display_name_en": name,
        "category": "device",
        "base": "rastro.Unknown",
        "icon": "icons/widget.svg",
        "value_property": "name",
        "display_property": "name",
        "normalizer": "lower",
        "properties": [{"name": "name", "type": "string", "required": True, "matching": "strict"}],
        "sample_value": "w-1",
    }
    e.update(over)
    return e


def manifest(pkg: str = "acme", **over: Any) -> dict[str, Any]:
    m: dict[str, Any] = {
        "id": pkg,
        "version": "1.0.0",
        "contract": 1,
        "name": "Paquete de prueba",
        "author": "Pruebas",
        "license": "MIT",
    }
    m.update(over)
    return m


def files(pkg: str = "acme", man: dict[str, Any] | None = None, **over: Any) -> dict[str, bytes]:
    """Ficheros de un paquete válido; `over` añade o sustituye rutas (None las quita)."""
    out: dict[str, bytes] = {
        "package.yaml": yaml.safe_dump(man if man is not None else manifest(pkg)).encode(),
        "entities/main.yaml": yaml.safe_dump([entity(pkg)]).encode(),
        "icons/widget.svg": SVG.encode(),
    }
    for k, v in over.items():
        k = re.sub(r"(?<!_)_(yaml|svg|md|txt)$", r".\1", k.replace("__", "/"))
        if v is None:
            out.pop(k, None)
        else:
            out[k] = v if isinstance(v, bytes) else str(v).encode()
    return out


def make_zip(
    members: dict[str, bytes] | list[tuple[str, bytes]],
    *,
    prefix: str = "",
    compress: int = zipfile.ZIP_DEFLATED,
) -> bytes:
    items = list(members.items()) if isinstance(members, dict) else members
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compress) as z:
        for name, data in items:
            z.writestr(prefix + name, data)
    return buf.getvalue()


def pkg_zip(pkg: str = "acme", **over: Any) -> bytes:
    return make_zip(files(pkg, **over))


def new_key() -> tuple[Ed25519PrivateKey, str]:
    k = Ed25519PrivateKey.generate()
    pub = k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return k, base64.b64encode(pub).decode()


def sign(key: Ed25519PrivateKey, data: bytes) -> bytes:
    return key.sign(hashlib.sha256(data).digest())


def sig_b64(key: Ed25519PrivateKey, data: bytes) -> bytes:
    return base64.b64encode(sign(key, data))


def raw_zip_entry(name: bytes, data: bytes, *, flag: int = 0, external: int = 0) -> bytes:
    """Zip de un solo fichero escrito a mano (sin compresión) para controlar el nombre en bruto."""
    crc = zlib.crc32(data)
    local = struct.pack(
        "<IHHHHHIIIHH", 0x04034B50, 20, flag, 0, 0, 0, crc, len(data), len(data), len(name), 0
    )
    local += name + data
    cd = struct.pack(
        "<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, flag, 0, 0, 0, crc, len(data), len(data),
        len(name), 0, 0, 0, 0, external, 0,
    )  # fmt: skip
    cd += name
    end = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 1, 1, len(cd), len(local), 0)
    return local + cd + end


async def post_zip(
    admin: Client,
    data: bytes | None,
    *,
    sig: bytes | str | None = None,
    allow_unsigned: Any = True,
    accept_terms: Any = None,
    extra: dict[str, Any] | None = None,
    fname: str = "p.zip",
) -> Any:
    form: dict[str, Any] = {}
    if allow_unsigned is not None:
        form["allow_unsigned"] = (
            str(allow_unsigned).lower() if isinstance(allow_unsigned, bool) else allow_unsigned
        )
    if accept_terms is not None:
        form["accept_terms"] = (
            str(accept_terms).lower() if isinstance(accept_terms, bool) else accept_terms
        )
    form.update(extra or {})
    fl: dict[str, Any] = {}
    if data is not None:
        fl["file"] = (fname, data, "application/zip")
    if sig is not None:
        fl["sig"] = (
            "p.sig",
            sig if isinstance(sig, bytes) else sig.encode(),
            "application/octet-stream",
        )
    return await admin.post("/api/admin/packages", data=form, files=fl or None)


async def listing(admin: Client) -> dict[str, Any]:
    r = await admin.get("/api/admin/packages")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def ids(body: dict[str, Any]) -> set[str]:
    return {p["id"] for p in body["packages"]}


async def catalog_types(admin: Client) -> set[str]:
    r = await admin.get("/api/catalog/entity-types")
    assert r.status_code == 200, r.text
    return {t["id"] for t in r.json()["types"]}


def detail(r: Any) -> Any:
    try:
        return r.json().get("detail")
    except Exception:
        return None


async def rejects(
    admin: Client, data: bytes | None, status: int, *codes: str, **kw: Any
) -> dict[str, Any]:
    """Instala, espera el rechazo con ese estado y código, y comprueba que no quedó nada."""
    before = ids(await listing(admin))
    r = await post_zip(admin, data, **kw)
    assert r.status_code == status, (r.status_code, r.text[:400])
    body: dict[str, Any] = r.json()
    if codes:
        assert body.get("detail") in codes, body
    assert ids(await listing(admin)) == before
    return body


def noise(n: int, seed: int = 11) -> bytes:
    """Texto poco comprimible (para no disparar la proporción de zip_bomb sin querer)."""
    rnd = random.Random(seed)  # noqa: S311
    return bytes(rnd.choice(b"abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(n))
