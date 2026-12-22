"""Analizador de la lista de nodos de salida de Tor (`torbulkexitlist`): una IPv4 por línea.

Función pura: lee los ficheros que se le pasan y entrega registros. Ignora lo que no es una IPv4
(comentarios, líneas vacías, IPv6) y las repeticiones. Un fichero sin ninguna IPv4 (una página de
error, un cuerpo vacío) es un error: así el núcleo conserva la generación anterior en vez de
sustituirla por una lista vacía.
"""

import ipaddress
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from rastro_sdk.datasets import DatasetRecordIn


def parse(
    files: Mapping[str, Path], settings: Mapping[str, Any], partition: str | None
) -> Iterator[DatasetRecordIn]:
    seen: set[str] = set()
    for path in files.values():
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                text = line.strip()
                if not text or text.startswith("#"):
                    continue
                try:
                    ip = ipaddress.IPv4Address(text)
                except ValueError:
                    continue
                key = str(ip)
                if key not in seen:
                    seen.add(key)
                    yield DatasetRecordIn(key=key, name=key)
    if not seen:
        raise ValueError("la lista de nodos de salida de Tor no trae ninguna IPv4")
