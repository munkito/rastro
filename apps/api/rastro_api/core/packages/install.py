"""Instalar y desinstalar un paquete (F6 · E5, docs/api/F6.md «Paquetes»).

Instalar, en este orden (el primer fallo rechaza con su código):
1. firma: válida contra una clave de confianza; sin firma solo con `allow_unsigned`; una firma
   presente que no vale se rechaza siempre;
2. el zip, con los topes de `safe_io` y solo ficheros declarativos (`read_package`);
3. id: ni uno del núcleo ni reservado; tipos con el espacio de nombres del paquete; patrones
   (`validation`, `regex_detect`) que el motor lineal RE2 admita (CWE-1333);
4. términos (`disclaimer` y licencias de `sources`): hay que aceptarlos;
5. con la generación bloqueada (`bump`): que no esté ya instalado, que el catálogo resultante
   valide (herencia, iconos, prioridades de detección) y que sus servidores remotos valgan;
6. sus machines (F5): forma (`read_package`) y, con el catálogo resultante, el validador contra
   los transforms en uso; una con problemas bloqueantes rechaza el paquete entero (422
   `package_machine_invalid`, con los problemas por fichero);
7. guardar ficheros, servidores y auditoría en la misma transacción.

Desinstalar: con la generación bloqueada, 409 si hay entidades de sus tipos en algún grafo; si
no, se borran el paquete, sus ficheros y sus servidores remotos.
"""

import asyncio
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.catalog import generation
from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.machines.validation import check, current_transforms
from rastro_api.core.packages import signature
from rastro_api.core.packages.errors import Rejected
from rastro_api.core.packages.runtime import CatalogRuntime
from rastro_api.core.packages.servers import add_servers, check_servers
from rastro_api.core.packages.stored import StoredPackage, load_installed
from rastro_api.db.graph_models import Entity
from rastro_api.db.models import User
from rastro_api.db.package_models import InstalledPackage, InstalledPackageFile
from rastro_api.db.remote_models import RemoteServer
from rastro_sdk.catalog_regex import unsupported_patterns
from rastro_sdk.machines.model import Problem, blocking
from rastro_sdk.package_archive import (
    PackageArchive,
    PackageError,
    PackageMachineError,
    read_package,
)
from rastro_sdk.package_cli import RESERVED_IDS

# ids que no puede usar un paquete: los prefijos de tipos y transforms del núcleo


@dataclass(frozen=True)
class Upload:
    data: bytes
    signature: bytes | None
    accept_terms: bool
    allow_unsigned: bool
    source: str  # "upload" o "url"
    url: str | None = None  # sin consulta ni fragmento


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def terms_of(manifest: dict[str, Any]) -> dict[str, Any] | None:
    """Lo que el admin acepta al instalar: el `disclaimer` y las condiciones de sus fuentes."""
    sources = [
        {"id": s["id"], "license": s["license"], "docs_url": s["docs_url"]}
        for s in manifest.get("sources", [])
    ]
    disclaimer = manifest.get("disclaimer")
    if not disclaimer and not sources:
        return None
    return {"disclaimer": disclaimer, "sources": sources}


def check_signature(up: Upload) -> str | None:
    if up.signature is None:
        if not up.allow_unsigned:
            raise Rejected(
                422,
                "signature_required",
                "el paquete no viene firmado: marca «Instalar sin firma» para instalarlo igual",
            )
        return None
    try:
        return signature.verify(up.data, up.signature)
    except signature.SignatureRejected as exc:
        raise Rejected(422, "signature_invalid", str(exc)) from None


def machine_rejection(problems: dict[str, list[Problem]]) -> Rejected:
    return Rejected(
        422,
        "package_machine_invalid",
        "alguna machine del paquete no valida",
        {"problems": {f: [p.to_dict() for p in ps] for f, ps in sorted(problems.items())}},
    )


def read_archive(up: Upload, max_bytes: int) -> PackageArchive:
    try:
        return read_package(up.data, max_bytes=max_bytes)
    except PackageMachineError as exc:
        raise machine_rejection(exc.problems) from None
    except PackageError as exc:
        status = 413 if exc.code == "package_too_large" else 422
        raise Rejected(status, exc.code, exc.message) from None


def check_no_datasets(archive: PackageArchive) -> None:
    """F6b-1 (ADR 0015): los conjuntos de datos llevan un analizador, que es código; solo los
    declaran los paquetes de `plugins/`."""
    if archive.manifest.get("datasets"):
        raise Rejected(
            422,
            "package_invalid",
            "un paquete instalable no puede declarar conjuntos de datos (datasets)",
            {"problems": ["datasets: solo en paquetes de plugins/ (el analizador es código)"]},
        )


def check_no_entity_details(archive: PackageArchive) -> None:
    """F6c (ADR 0018): `neighbors.match` es una expresión regular que evalúa el navegador; solo la
    declaran los paquetes de `plugins/`, que son del despliegue."""
    if archive.manifest.get("entity_details"):
        raise Rejected(
            422,
            "package_invalid",
            "un paquete instalable no puede declarar datos por tipo (entity_details)",
            {"problems": ["entity_details: solo en paquetes de plugins/"]},
        )


def check_identity(archive: PackageArchive, rt: CatalogRuntime) -> None:
    pkg = archive.id
    if pkg in RESERVED_IDS or pkg in rt.builtin_ids:
        raise Rejected(409, "package_id_reserved", f"el id {pkg!r} es del núcleo o reservado")
    bad = [
        str(t.get("id"))[:100]
        for t in archive.types
        if not str(t.get("id", "")).startswith(f"{pkg}.")
    ]
    if bad:
        raise Rejected(
            422,
            "type_namespace",
            f"los tipos de un paquete deben empezar por {pkg}.",
            {"types": bad[:50]},
        )


def check_regexes(archive: PackageArchive) -> None:
    """Los patrones se evalúan con RE2 (lineal): uno que necesite retroceso no se admite."""
    bad = [where for t in archive.types for where in unsupported_patterns(t)]
    if bad:
        raise Rejected(
            422,
            "type_regex_unsupported",
            "expresiones con referencias hacia atrás o anticipación: el motor lineal no las admite",
            {"patterns": bad[:50]},
        )


async def check_machines(
    db: AsyncSession, rt: CatalogRuntime, archive: PackageArchive, catalog: CatalogService
) -> None:
    """Las machines del paquete contra el catálogo resultante y los transforms en uso. Un
    transform deshabilitado no rechaza: la machine queda «no disponible» (F5-02)."""
    if not archive.machines:
        return
    transforms = await current_transforms(db, rt.registry)
    problems = {
        name: found
        for name, defn in archive.machines.items()
        if (found := blocking(check(defn, catalog, transforms).problems))
    }
    if problems:
        raise machine_rejection(problems)


async def install(
    db: AsyncSession, rt: CatalogRuntime, up: Upload, admin: User, *, max_bytes: int
) -> tuple[InstalledPackage, list[RemoteServer]]:
    """Instala o lanza `Rejected`. Deja la transacción lista para `commit`."""
    signer = check_signature(up)
    # descomprimir y analizar YAML es CPU: fuera del bucle de eventos (F51)
    archive = await asyncio.to_thread(read_archive, up, max_bytes)
    check_no_datasets(archive)
    check_no_entity_details(archive)
    check_identity(archive, rt)
    check_regexes(archive)
    terms = terms_of(archive.manifest)
    if terms is not None and not up.accept_terms:
        raise Rejected(
            422, "terms_not_accepted", "hay que aceptar los términos del paquete", {"terms": terms}
        )
    gen = await generation.bump(db)  # pone en fila las instalaciones y desinstalaciones
    if await db.get(InstalledPackage, archive.id) is not None:
        raise Rejected(
            409,
            "package_exists",
            f"{archive.id} ya está instalado: para actualizarlo, desinstálalo e instala el nuevo",
        )
    new = StoredPackage(archive.id, archive.files)
    catalog, broken = await rt.build([*await load_installed(db), new], gen)
    if archive.id in broken:
        raise Rejected(
            422,
            "package_invalid",
            "los tipos del paquete no validan",
            {"problems": broken[archive.id]},
        )
    await check_machines(db, rt, archive, catalog)
    servers = check_servers(archive.id, archive.manifest.get("remote_servers", []), catalog)
    digest = sha256(up.data)
    row = InstalledPackage(
        id=archive.id,
        version=archive.version,
        name=str(archive.manifest["name"]),
        sha256=digest,
        size=len(up.data),
        signer=signer,
        source=up.source,
        source_url=up.url,
        terms_sha256=sha256(json.dumps(terms, sort_keys=True).encode()) if terms else None,
        manifest=archive.manifest,
        type_ids=sorted(str(t["id"]) for t in archive.types),
        installed_by=admin.id,
    )
    db.add(row)
    await db.flush()
    db.add_all(
        InstalledPackageFile(package_id=archive.id, path=p, data=d)
        for p, d in sorted(archive.files.items())
    )
    server_rows = await add_servers(db, archive.id, servers, admin.id)
    record(
        db,
        actor=admin.username,
        action="package.installed",
        target=archive.id,
        details={
            "version": archive.version,
            "sha256": digest,
            "bytes": len(up.data),
            "signer": signer or signature.UNSIGNED,
            "source": up.source,
            "url": up.url,
            "terms_accepted": terms is not None,
            "terms_sha256": row.terms_sha256,
            "types": row.type_ids,
            "servers": [s["name"] for s in servers],
            "machines": sorted(d.id for d in archive.machines.values()),
            "generation": gen,
        },
    )
    return row, server_rows


async def uninstall(
    db: AsyncSession, rt: CatalogRuntime, pkg_id: str, admin: User
) -> dict[str, Any]:
    """Desinstala o lanza `Rejected` (404, 409 del núcleo o en uso). Lista para `commit`."""
    if pkg_id in rt.builtin_ids:
        raise Rejected(409, "package_builtin", "un paquete del núcleo no se desinstala")
    gen = await generation.bump(db)
    row = await db.get(InstalledPackage, pkg_id, with_for_update=True)
    if row is None:
        raise Rejected(404, "not_found", "no hay ningún paquete instalado con ese id")
    in_use = int(
        await db.scalar(
            select(func.count()).select_from(Entity).where(Entity.type_id.in_(row.type_ids))
        )
        or 0
    )
    if in_use:
        raise Rejected(
            409,
            "package_in_use",
            f"hay {in_use} entidades de sus tipos en los grafos: bórralas antes de desinstalarlo",
            {"entities": in_use},
        )
    servers = (
        await db.scalars(select(RemoteServer).where(RemoteServer.package_id == pkg_id))
    ).all()
    for server in servers:
        await db.delete(server)
    out = {
        "id": pkg_id,
        "version": row.version,
        "sha256": row.sha256,
        "types": list(row.type_ids),
        "servers": sorted(s.name for s in servers),
        "generation": gen,
    }
    await db.delete(row)
    record(db, actor=admin.username, action="package.uninstalled", target=pkg_id, details=out)
    return out
