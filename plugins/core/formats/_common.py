"""Utilidades compartidas por los formatos del paquete core. Todo es puro y síncrono."""

import hashlib
import io
import json
import math
import zipfile
import zlib
from typing import Any

from rastro_sdk.safe_io import FormatError

CHUNK = 64 * 1024


def put(zf: zipfile.ZipFile, name: str, body: bytes, *, stored: bool = False) -> None:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, body)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dumps(obj: Any) -> bytes:
    """JSON determinista: claves ordenadas y UTF-8 sin escapar."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def plain(obj: Any) -> Any:
    """Convierte mappings y secuencias a dict y list, para serializar."""
    if isinstance(obj, dict) or hasattr(obj, "items"):
        return {str(k): plain(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [plain(v) for v in obj]
    return obj


def gunzip_bounded(data: bytes, budget: int) -> bytes:
    """Descomprime gzip sin pasar de `budget` bytes. Si se pasa, `zip_bomb`."""
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    out = io.BytesIO()
    buf = data
    try:
        while True:
            chunk = d.decompress(buf, CHUNK)
            buf = d.unconsumed_tail
            out.write(chunk)
            if out.tell() > budget:
                raise FormatError(
                    "zip_bomb", "Una evidencia se expande demasiado al descomprimirla"
                )
            if d.eof or (not chunk and not buf):
                break
    except zlib.error:
        raise FormatError("gzip_invalid", "Una evidencia está dañada (gzip)") from None
    if not d.eof:
        raise FormatError("gzip_invalid", "Una evidencia está incompleta (gzip)")
    return out.getvalue()  # sin copia extra


def check_cap(n: int, limit: int, what: str) -> None:
    """Para al pasar `limit` mientras se construye, no después de llenar la memoria."""
    if n > limit:
        raise FormatError(
            "too_many_items",
            f"El fichero da más de {limit} {what}: divídelo en varias importaciones",
        )


def to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"número no válido: {str(value)[:40]!r}") from None
    return num if math.isfinite(num) else None  # NaN o infinito: como si no viniera


def to_int(value: Any, default: int = 0) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise ValueError("número no válido")
    try:
        f = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"número no válido: {str(value)[:40]!r}") from None
    if f != int(f):
        raise ValueError(f"se esperaba un entero: {str(value)[:40]!r}")
    return int(f)


def json_container(text: str) -> Any:
    """Si `text` es un objeto o lista JSON, lo devuelve interpretado; si no, el texto."""
    if text[:1] in ("{", "["):
        try:
            val = json.loads(text)
        except ValueError:
            return text
        if isinstance(val, dict | list):
            return val
    return text
