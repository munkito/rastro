"""Utilidades compartidas por los transforms del paquete `webtech` (copia adaptada de `core`:
un paquete no importa a otro)."""

from urllib.parse import urlsplit

PACKAGE = "webtech"


class SourceError(Exception):
    """Error de la fuente que se muestra tal cual en el panel de salida."""


def origin(url: str) -> str:
    """`scheme://host[:puerto]` de una URL: sin credenciales, ruta ni consulta."""
    parts = urlsplit(url)
    try:
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        port = ""
    host = parts.hostname or ""
    return f"{parts.scheme}://{'[' + host + ']' if ':' in host else host}{port}"


def host_of(url: str) -> str:
    """`host[:puerto]` para los mensajes: sin credenciales, ruta ni consulta."""
    return origin(url).split("://", 1)[-1] or "el sitio"
