"""Utilidades compartidas por las pruebas adversariales de safe_io (sin lógica de prueba)."""

import io
import re
import struct
import time
import tracemalloc
import zipfile
from contextlib import contextmanager

import pytest

from rastro_sdk.safe_io import (
    FormatError,
    Limits,
    open_zip,
)

MB = 2**20
CODE_RE = re.compile(r"^[a-z][a-z0-9_]+$")


@contextmanager
def bounded(max_mb: int = 300, max_s: float = 20.0):
    tracemalloc.start()
    t0 = time.monotonic()
    try:
        yield
    finally:
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    assert peak < max_mb * MB, f"pico de memoria {peak / MB:.0f} MB"
    assert time.monotonic() - t0 < max_s, "tardó demasiado"


def make_zip(files: dict, **kw) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, **kw) as zf:
        for name, body in files.items():
            zf.writestr(name, body)
    return buf.getvalue()


def open_and_read(data: bytes, limits: Limits | None = None) -> dict[str, bytes]:
    z = open_zip(data, limits) if limits else open_zip(data)
    return {n: z.read(n) for n in z.names()}


def expect_zip_error(
    data: bytes, limits: Limits | None = None, code: str | None = None
) -> FormatError:
    with pytest.raises(FormatError) as ei:
        open_and_read(data, limits)
    assert CODE_RE.match(ei.value.code), ei.value.code
    assert code is None or ei.value.code == code
    return ei.value


def bomb_zip(size: int = 250 * MB, name: str = "big.bin") -> bytes:
    buf = io.BytesIO()
    with (
        zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf,
        zf.open(name, "w") as f,
    ):
        z = b"\0" * MB
        for _ in range(size // MB):
            f.write(z)
    return buf.getvalue()


def lie_size(data: bytes, new: int) -> bytes:
    """Cambia el tamaño descomprimido declarado en las cabeceras local y central."""
    b = bytearray(data)
    for sig, off in ((b"PK\x01\x02", 24), (b"PK\x03\x04", 22)):
        i = b.find(sig)
        while i >= 0:
            b[i + off : i + off + 4] = struct.pack("<I", new)
            i = b.find(sig, i + 4)
    return bytes(b)
