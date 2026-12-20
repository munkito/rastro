"""Paquetes instalables de ejemplo para las pruebas (F6 · E5). Los usan también las de la API."""

import io
import zipfile

import yaml

ICON = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    b'stroke="currentColor"><circle cx="12" cy="12" r="10"/></svg>'
)

WIDGET = {
    "id": "acme.Widget",
    "display_name": "Artilugio",
    "display_name_en": "Widget",
    "category": "device",
    "base": "rastro.Unknown",
    "icon": "icons/widget.svg",
    "value_property": "serial",
    "display_property": "serial",
    "normalizer": "none",
    "properties": [{"name": "serial", "type": "string", "required": True, "matching": "strict"}],
    "sample_value": "W-001",
}


def manifest(pkg: str = "acme", **over: object) -> dict[str, object]:
    out: dict[str, object] = {
        "id": pkg,
        "version": "1.0.0",
        "contract": 1,
        "name": "Paquete de prueba",
        "author": "Pruebas",
        "license": "MIT",
    }
    out.update(over)
    return out


def files(
    pkg: str = "acme", *, types: list[dict[str, object]] | None = None, **over: object
) -> dict[str, bytes]:
    """Ficheros de un paquete válido: manifiesto, un tipo y su icono."""
    if types is None:
        types = [{**WIDGET, "id": f"{pkg}.Widget"}]
    return {
        "package.yaml": yaml.safe_dump(manifest(pkg, **over), allow_unicode=True).encode(),
        "entities/acme.yaml": yaml.safe_dump(types, allow_unicode=True).encode(),
        "icons/widget.svg": ICON,
    }


def raw_zip(entries: dict[str, bytes], *, compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression) as z:
        for name, body in entries.items():
            z.writestr(name, body)
    return buf.getvalue()


def with_info(base: dict[str, bytes], info: zipfile.ZipInfo, body: bytes) -> bytes:
    """Un zip con `base` y una entrada hecha a mano (enlaces, nombres raros...)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in base.items():
            z.writestr(name, data)
        z.writestr(info, body)
    return buf.getvalue()
