"""Analizador de `disposable_email_blocklist.conf` (disposable-email-domains, CC0).

Un dominio por línea.

Ignora comentarios, líneas vacías y lo que no es un dominio, y pasa a minúsculas. Un fichero sin
ningún dominio (página de error, cuerpo vacío) es un error: así el núcleo conserva la generación
anterior en vez de sustituirla por una lista vacía.
"""

import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from rastro_sdk.datasets import DatasetRecordIn

LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


def _is_domain(text: str) -> bool:
    labels = text.split(".")
    return (
        len(text) <= 253
        and len(labels) >= 2
        and all(LABEL.match(lb) for lb in labels)
        and not labels[-1].isdigit()
    )


def parse(
    files: Mapping[str, Path], settings: Mapping[str, Any], partition: str | None
) -> Iterator[DatasetRecordIn]:
    seen: set[str] = set()
    for path in files.values():
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                text = line.strip().lower().rstrip(".")
                if not text or text.startswith("#") or not _is_domain(text):
                    continue
                if text not in seen:
                    seen.add(text)
                    yield DatasetRecordIn(key=text, name=text)
    if not seen:
        raise ValueError("la lista de dominios desechables no trae ningún dominio")
