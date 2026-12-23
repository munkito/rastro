"""Ficheros de los conjuntos de datos en modo `file` (F6b-3 D3, ADR 0017).

Cada generación es un fichero `gen-<n>.mmdb` en `<raíz>/<id del conjunto>/` (volumen
`dataset_files` del worker, `RASTRO_DATASET_FILES_DIR`). Solo queda el de la generación vigente:
el sustituido se borra al instalar el nuevo, y si pasan `EXPIRE_AFTER` sin una comprobación
correcta (clave revocada, proveedor caído) se borra también el vigente, como pide la EULA de
GeoLite2 («destruir las versiones antiguas a los 30 días»).

`validate` abre el fichero con `maxminddb` antes de instalarlo: un fichero que no es MMDB, vacío
o sin nodos no llega a usarse. `lookup` mantiene abiertos los últimos `MAX_READERS` ficheros.
"""

import ipaddress
import os
import re
import shutil
import tempfile
import threading
from collections import OrderedDict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import maxminddb
from maxminddb.errors import InvalidDatabaseError

EXPIRE_AFTER = timedelta(days=30)
MAX_READERS = 8
_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}\.[a-z][a-z0-9_]{0,31}$")
_IP = re.compile(r"^[0-9A-Fa-f:.]{2,45}$")  # sin zona (%eth0), espacios ni saltos de línea


class InvalidFile(Exception):
    """El fichero extraído no es válido; el texto es para `datasets.last_error`."""


class FileMissing(Exception):
    """El fichero de la generación vigente no está (volumen recreado o borrado)."""


def root_dir(configured: str | None) -> Path:
    return Path(configured) if configured else Path(tempfile.gettempdir()) / "rastro-datasets"


def dataset_dir(root: Path, dataset_id: str) -> Path:
    if not _ID.match(dataset_id):  # el id sale del manifiesto validado; aun así, nunca una ruta
        raise ValueError(f"id de conjunto no válido: {dataset_id!r}")
    return root / dataset_id


def gen_path(root: Path, dataset_id: str, generation: int) -> Path:
    return dataset_dir(root, dataset_id) / f"gen-{int(generation)}.mmdb"


def validate(path: Path) -> int:
    """Abre el MMDB y devuelve su número de nodos. `InvalidFile` si no sirve."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise InvalidFile("el extractor no dejó un fichero MMDB")
    try:
        reader = maxminddb.open_database(str(path), maxminddb.MODE_FILE)
    except (InvalidDatabaseError, ValueError, OSError):
        raise InvalidFile("el fichero descargado no es una base MMDB válida") from None
    try:
        meta = reader.metadata()
        if meta.node_count < 1 or meta.ip_version not in (4, 6):
            raise InvalidFile("la base MMDB está vacía")
        reader.get("1.1.1.1")  # recorre el árbol una vez: un árbol roto falla aquí
    except (InvalidDatabaseError, ValueError, OSError):
        raise InvalidFile("la base MMDB está dañada") from None
    finally:
        reader.close()
    return int(meta.node_count)


def install(src: Path, root: Path, dataset_id: str, generation: int) -> Path:
    """Coloca `src` como la generación `generation`. Atómico en el destino: se copia a un `.part`
    junto al destino (el temporal puede estar en otro volumen) y se renombra."""
    target = gen_path(root, dataset_id, generation)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    try:
        shutil.copyfile(src, part)
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return target


def remove_except(root: Path, dataset_id: str, keep: int | None) -> int:
    """Borra las generaciones (y restos `.part`) salvo `keep`; con None, todas. Devuelve cuántas."""
    folder = dataset_dir(root, dataset_id)
    if not folder.is_dir():
        return 0
    keep_name = None if keep is None else gen_path(root, dataset_id, keep).name
    removed = 0
    for f in folder.iterdir():
        if f.name == keep_name or not (f.name.startswith("gen-") or f.suffix == ".part"):
            continue
        _forget(f)
        if f.is_dir() and not f.is_symlink():  # algo ajeno con nombre de generación
            shutil.rmtree(f, ignore_errors=True)
        else:
            f.unlink(missing_ok=True)
        removed += 1
    return removed


def expired(last_ok: datetime | None, now: datetime) -> bool:
    return last_ok is not None and now - last_ok > EXPIRE_AFTER


# ---------------------------------------------------------------- lectura

_readers: "OrderedDict[str, Any]" = OrderedDict()
_lock = threading.Lock()


def _forget(path: Path) -> None:
    with _lock:
        reader = _readers.pop(str(path), None)
    if reader is not None:
        reader.close()


def _reader(path: Path) -> Any:
    key = str(path)
    with _lock:
        found = _readers.get(key)
        if found is not None:
            _readers.move_to_end(key)
            return found
    # Solo el fichero regular que instalamos: un enlace (aunque apunte a otro MMDB), una carpeta o
    # un fichero roto o vacío cuentan como «falta» y el conjunto se vuelve a descargar.
    if path.is_symlink() or not path.is_file():
        raise FileMissing(key)
    try:
        reader = maxminddb.open_database(key, maxminddb.MODE_MMAP)
    except (InvalidDatabaseError, ValueError, OSError):
        raise FileMissing(key) from None
    with _lock:
        _readers[key] = reader
        while len(_readers) > MAX_READERS:
            _, old = _readers.popitem(last=False)
            old.close()
    return reader


def parse_ip(ip: str) -> str:
    """La IP en forma canónica. `ValueError` si no lo es (con zona, espacios o basura)."""
    raw = ip.strip(" ") if isinstance(ip, str) else ""
    if not _IP.match(raw):
        raise ValueError(f"{ip!r} no es una IP")
    return str(ipaddress.ip_address(raw))


def lookup(path: Path, ip: str) -> dict[str, Any] | None:
    """El registro de la red que contiene `ip`, o None. `FileMissing` si el fichero no está."""
    addr = parse_ip(ip)
    reader = _reader(path)
    try:
        found = reader.get(addr)
    except ValueError:  # IPv6 en una base solo IPv4
        return None
    except InvalidDatabaseError:
        _forget(path)
        raise FileMissing(str(path)) from None
    return found if isinstance(found, dict) else None
