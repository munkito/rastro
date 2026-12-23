"""Actualización de un conjunto en modo `file` y descarga con la clave de su fuente (F6b-3 D3,
ADR 0017). La llama `refresh.py` con la reserva puesta.

1. Con `auth: source_key`, la clave de la organización para la fuente (`account_id:license_key`
   en GeoLite2) va en `Authorization: Basic`. Sin clave, `Fail` con qué hacer; la clave nunca
   sale en un error, en la auditoría ni en los registros. httpx no reenvía la cabecera si la
   descarga redirige a otro host (MaxMind redirige a su almacén).
2. Si hay generación y su fichero está, un `HEAD` mira `Last-Modified`: si no cambió, no se
   descarga (los `HEAD` no cuentan en el límite diario de MaxMind).
3. Se descarga, el extractor del paquete saca el fichero en el proceso hijo, `files.validate` lo
   abre y solo entonces se instala, se cambia de generación y se borra la anterior.
"""

import asyncio
import base64
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets import child, fetch, files, load
from rastro_api.core.datasets.base import Fail, Outcome, RefreshDeps, current_settings
from rastro_api.core.datasets.registry import DatasetEntry
from rastro_api.core.secrets import keys
from rastro_api.db.dataset_models import Dataset

EXTRA_OUTPUT = 64 * 1024 * 1024  # el MMDB descomprimido puede ocupar más que el tar.gz


async def auth_headers(deps: RefreshDeps, entry: DatasetEntry) -> dict[str, str]:
    """La cabecera de la clave de la fuente, o `{}` si el conjunto no la usa."""
    spec = entry.spec
    if spec.auth != "source_key":
        return {}
    where = f"falta la clave de {spec.source}: añádela en Administración → Transforms"
    if deps.master_key is None:
        raise Fail(where)
    async with AsyncSession(deps.engine) as db:
        secret = await keys.org_secret(db, deps.master_key, spec.source)
    secret = (secret or "").strip()
    if not secret:
        raise Fail(where)
    user, sep, password = secret.partition(":")
    if not sep or not user.strip() or not password.strip() or "\n" in secret:
        raise Fail(f"la clave de {spec.source} debe tener la forma id_de_cuenta:clave")
    token = base64.b64encode(f"{user.strip()}:{password.strip()}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def _job(deps: RefreshDeps, entry: DatasetEntry, row: Dataset, src: Path, out: Path) -> Any:
    spec = entry.spec
    return child.ParseJob(
        package_dir=str(entry.package_dir),
        parser=spec.parser,
        files={spec.urls[0]: str(src)},
        settings=current_settings(entry, row),
        partition=None,
        out=str(out),
        max_records=1,
        mem_mb=deps.mem_mb,
        cpu_seconds=int(deps.parse_timeout) + 1,
        max_output_bytes=spec.max_bytes + EXTRA_OUTPUT,
        kind="file",
    )


async def run_file(
    deps: RefreshDeps, entry: DatasetEntry, row: Dataset, client: Any, tmp: Path, now: datetime
) -> Outcome:
    spec = entry.spec
    url = spec.urls[0]
    root = files.root_dir(deps.files_root)
    auth = await auth_headers(deps, entry)
    current = files.gen_path(root, entry.id, row.generation)
    if row.generation_at is not None and row.last_modified and current.is_file():
        last = await fetch.head_last_modified(client, url, spec.hosts, auth=auth)
        if last == row.last_modified:
            return Outcome("unchanged", records=int(row.records), generation=row.generation)
    src, out = tmp / "file-0", tmp / "extracted"
    res = await fetch.download(client, url, spec.hosts, src, auth=auth)
    try:
        await child.run_parser(_job(deps, entry, row, src, out), timeout=deps.parse_timeout)
    except child.ParseFailed as exc:
        raise Fail(str(exc)) from None
    finally:
        src.unlink(missing_ok=True)
    try:
        nodes = await asyncio.to_thread(files.validate, out)
    except files.InvalidFile as exc:
        raise Fail(str(exc)) from None
    gen = row.generation + 1
    await asyncio.to_thread(files.install, out, root, entry.id, gen)
    try:
        await load.swap(
            deps.engine,
            entry.id,
            gen,
            records=nodes,
            now=now,
            values={"etag": res.etag, "last_modified": res.last_modified},
        )
    except BaseException:  # sin cambio de generación, el fichero nuevo sobra
        await asyncio.shield(asyncio.to_thread(files.remove_except, root, entry.id, row.generation))
        raise
    await asyncio.shield(asyncio.to_thread(files.remove_except, root, entry.id, gen))
    return Outcome("ok", records=nodes, generation=gen)
