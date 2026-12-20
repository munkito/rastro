"""Comprobación de seguridad de los iconos SVG de un paquete."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

MAX_SVG_BYTES = 32 * 1024
_FORBIDDEN = re.compile(
    r"<script|<foreignObject|<!DOCTYPE|<!ENTITY|<\?xml-stylesheet|\son[a-z]+\s*=|javascript:"
    r"|(?:xlink:)?href\s*=\s*[\"']?(?!#)|url\s*\(\s*[\"']?(?!#)|@import",
    re.IGNORECASE,
)


def svg_bytes_problems(name: str, raw: bytes) -> list[str]:
    """Problemas de un icono: tamaño, codificación, contenido activo, referencias externas
    (atributos `href` y `url(...)` de CSS que no apunten a `#`) o XML mal formado."""
    if len(raw) > MAX_SVG_BYTES:
        return [f"{name}: pesa más de {MAX_SVG_BYTES} bytes"]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return [f"{name}: no está en UTF-8"]
    if "\x00" in text:
        return [f"{name}: contiene el carácter nulo"]
    if _FORBIDDEN.search(text):
        return [f"{name}: contiene contenido activo o referencias externas"]
    try:
        root = ET.fromstring(text)  # noqa: S314 - sin DOCTYPE ni ENTITY, comprobado arriba
    except ET.ParseError as exc:
        return [f"{name}: XML mal formado ({exc})"]
    if not root.tag.endswith("svg"):
        return [f"{name}: la raíz no es <svg>"]
    return []


def svg_problems(path: Path) -> list[str]:
    """Como `svg_bytes_problems`, leyendo el fichero."""
    if not path.is_file():
        return [f"no existe el icono {path.name}"]
    return svg_bytes_problems(path.name, path.read_bytes())
