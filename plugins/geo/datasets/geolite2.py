"""Extractor de GeoLite2 (F6b-3 D3, ADR 0017): saca del `tar.gz` de MaxMind el único `.mmdb`.

Corre en el proceso hijo del núcleo. Nunca extrae al disco con las rutas del archivo: solo lee
miembros regulares que acaban en `.mmdb` y copia su contenido a `out`, con tope de tamaño. El
núcleo abre después el fichero para validarlo.
"""

import shutil
import tarfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

MAX_MMDB = 128 * 1024 * 1024
MAX_MEMBERS = 50


def extract(files: Mapping[str, Path], settings: Mapping[str, Any], out: Path) -> None:
    (src,) = files.values()
    with tarfile.open(src, mode="r:gz") as tar:
        found = []
        for i, member in enumerate(tar):
            if i >= MAX_MEMBERS:
                raise ValueError("el archivo tiene demasiados ficheros")
            if member.isreg() and member.name.endswith(".mmdb"):
                found.append(member)
        if len(found) != 1:
            raise ValueError("el archivo debe traer exactamente una base .mmdb")
        member = found[0]
        if member.size > MAX_MMDB:
            raise ValueError("la base .mmdb pasa del tope")
        data = tar.extractfile(member)
        if data is None:
            raise ValueError("no se pudo leer la base .mmdb")
        with data, out.open("wb") as dest:
            shutil.copyfileobj(data, dest, length=1024 * 1024)
