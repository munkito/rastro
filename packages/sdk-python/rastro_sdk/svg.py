"""Comprobación de seguridad de los iconos SVG de un paquete."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

MAX_SVG_BYTES = 32 * 1024
_FORBIDDEN = re.compile(
    r"<script|<foreignObject|<!DOCTYPE|<!ENTITY|\son[a-z]+\s*=|javascript:|(?:xlink:)?href\s*=\s*[\"']?(?!#)",
    re.IGNORECASE,
)


def svg_problems(path: Path) -> list[str]:
    """Problemas de un icono: tamaño, contenido activo, referencias externas o XML mal formado."""
    if not path.is_file():
        return [f"no existe el icono {path.name}"]
    raw = path.read_bytes()
    if len(raw) > MAX_SVG_BYTES:
        return [f"{path.name}: pesa más de {MAX_SVG_BYTES} bytes"]
    text = raw.decode("utf-8", errors="replace")
    if _FORBIDDEN.search(text):
        return [f"{path.name}: contiene contenido activo o referencias externas"]
    try:
        root = ET.fromstring(text)  # noqa: S314 - sin DOCTYPE ni ENTITY, comprobado arriba
    except ET.ParseError as exc:
        return [f"{path.name}: XML mal formado ({exc})"]
    if not root.tag.endswith("svg"):
        return [f"{path.name}: la raíz no es <svg>"]
    return []
