"""Paquetes instalados guardados en la BD y su copia temporal en disco para cargarlos."""

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.package_models import InstalledPackage, InstalledPackageFile
from rastro_sdk.package_archive import ALLOWED


@dataclass(frozen=True)
class StoredPackage:
    id: str
    files: dict[str, bytes]


async def load_installed(db: AsyncSession) -> list[StoredPackage]:
    """Todos los paquetes instalados, con sus ficheros, en orden de id."""
    ids = (await db.scalars(select(InstalledPackage.id).order_by(InstalledPackage.id))).all()
    files: dict[str, dict[str, bytes]] = {i: {} for i in ids}
    rows = await db.execute(
        select(
            InstalledPackageFile.package_id, InstalledPackageFile.path, InstalledPackageFile.data
        )
    )
    for pkg, path, data in rows:
        if pkg in files:
            files[pkg][path] = data
    return [StoredPackage(i, files[i]) for i in ids]


def materialize(pkg: StoredPackage, root: Path) -> Path:
    """Escribe el paquete en `root/<id>/` para el cargador de catálogo. Las rutas ya se
    revisaron al instalar; se vuelven a comprobar por si la BD se tocó a mano."""
    dest = root / pkg.id
    for path, data in pkg.files.items():
        if not ALLOWED.match(path):
            raise ValueError(f"{pkg.id}: ruta no permitida en la BD: {path[:200]!r}")
        target = dest / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return dest
