"""Paquetes instalables de prueba y llamadas a la API de paquetes (F6 · E5)."""

import base64
from typing import Any

import httpx
import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from rastro_api.core.packages import signature
from rastro_sdk import package_sign
from rastro_sdk.package_archive import pack

ICON = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    b'stroke="currentColor"><rect x="4" y="4" width="16" height="16"/></svg>'
)


def widget(pkg: str = "acme", name: str = "Widget", **over: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": f"{pkg}.{name}",
        "display_name": "Artilugio",
        "display_name_en": "Widget",
        "category": "device",
        "base": "rastro.Unknown",
        "icon": "icons/widget.svg",
        "value_property": "serial",
        "display_property": "serial",
        "normalizer": "none",
        "properties": [
            {"name": "serial", "type": "string", "required": True, "matching": "strict"}
        ],
        "sample_value": "W-001",
    }
    out.update(over)
    return out


def files(
    pkg: str = "acme", *, types: list[dict[str, Any]] | None = None, **manifest: Any
) -> dict[str, bytes]:
    head: dict[str, Any] = {
        "id": pkg,
        "version": "1.0.0",
        "contract": 1,
        "name": "Paquete de prueba",
        "author": "Pruebas",
        "license": "MIT",
    }
    head.update(manifest)
    return {
        "package.yaml": yaml.safe_dump(head, allow_unicode=True).encode(),
        "entities/tipos.yaml": yaml.safe_dump(
            types if types is not None else [widget(pkg)], allow_unicode=True
        ).encode(),
        "icons/widget.svg": ICON,
    }


def zip_of(pkg: str = "acme", **kw: Any) -> bytes:
    return pack(files(pkg, **kw))


async def upload(
    client: httpx.AsyncClient,
    data: bytes,
    *,
    sig: bytes | None = None,
    accept_terms: bool | str = False,
    allow_unsigned: bool | str = True,
) -> httpx.Response:
    parts: dict[str, Any] = {"file": ("paquete.zip", data, "application/zip")}
    if sig is not None:
        parts["sig"] = ("paquete.zip.sig", sig, "text/plain")
    fields = {
        "accept_terms": str(accept_terms).lower(),
        "allow_unsigned": str(allow_unsigned).lower(),
    }
    return await client.post("/api/admin/packages", files=parts, data=fields)


async def install_ok(client: httpx.AsyncClient, data: bytes | None = None, **kw: Any) -> Any:
    r = await upload(client, data if data is not None else zip_of(), **kw)
    assert r.status_code == 201, r.text
    return r.json()


class Signer:
    """Una clave Ed25519 de prueba, de confianza mientras dure la prueba."""

    def __init__(self) -> None:
        self.key = Ed25519PrivateKey.generate()
        self.public = package_sign.public_text(self.key.public_key())
        self.fingerprint = package_sign.fingerprint(self.key.public_key())

    def sign(self, data: bytes) -> bytes:
        return package_sign.sign(data, self.key)

    def raw(self, data: bytes) -> bytes:
        return base64.b64decode(self.sign(data))


def trust(monkeypatch: pytest.MonkeyPatch, *signers: Signer, extra: str = "") -> None:
    raw = ",".join([s.public for s in signers] + ([extra] if extra else []))
    monkeypatch.setattr(signature, "trusted_keys", lambda: signature.parse_keys(raw))
