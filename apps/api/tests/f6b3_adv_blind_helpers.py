"""Ayudas de las pruebas adversariales a ciegas de F6b-3 (conjuntos en fichero con clave):
tar.gz y MMDB de prueba, clave de la fuente `maxmind`, actualización contra respx."""

import io
import tarfile
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import respx
from mmdb_writer import MMDBWriter
from netaddr import IPSet
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.core.datasets.refresh import Outcome, refresh
from rastro_api.core.datasets.registry import DatasetRegistry, load_dataset_registry
from rastro_api.core.secrets import keys
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset
from rastro_api.db.models import User
from tests.dataset_fixtures import deps

ASN = "geo.geolite2_asn"
ASN_URL = "https://download.maxmind.com/geoip/databases/GeoLite2-ASN/download?suffix=tar.gz"
MASTER = b"m" * 32
GOOD_KEY = "123456:SUPERSECRETLICENSEKEY9876"
LAST_MOD = "Tue, 01 Dec 2026 10:00:00 GMT"
NEXT_MOD = "Wed, 02 Dec 2026 10:00:00 GMT"


def real_registry() -> DatasetRegistry:
    return load_dataset_registry(default_plugins_dir())


def make_mmdb(path: Path, *, asn: int = 64500, v6: bool = False, **meta: Any) -> bytes:
    """MMDB mínimo con la red 1.2.3.0/24 (o 2001:db8::/32 en IPv6) -> AS `asn`."""
    writer = MMDBWriter(
        ip_version=6 if v6 else 4,
        database_type=meta.pop("database_type", "GeoLite2-ASN"),
        **meta,
    )
    net = "2001:db8::/32" if v6 else "1.2.3.0/24"
    writer.insert_network(
        IPSet([net]),
        {"autonomous_system_number": asn, "autonomous_system_organization": "ACME"},
    )
    writer.to_db_file(str(path))
    return path.read_bytes()


def tar_gz(members: list[tuple[tarfile.TarInfo, bytes | None]]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for info, data in members:
            tf.addfile(info, io.BytesIO(data) if data is not None else None)
    return buf.getvalue()


def reg(name: str, data: bytes, **kw: Any) -> tuple[tarfile.TarInfo, bytes]:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    for k, v in kw.items():
        setattr(info, k, v)
    return info, data


def link(name: str, target: str, kind: bytes) -> tuple[tarfile.TarInfo, None]:
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = target
    return info, None


def good_tar(
    tmp: Path, asn: int = 64500, name: str = "GeoLite2-ASN_2026/GeoLite2-ASN.mmdb"
) -> bytes:
    return tar_gz([reg(name, make_mmdb(tmp / f"g{asn}.mmdb", asn=asn))])


class ZeroReader(io.RawIOBase):
    def __init__(self, n: int) -> None:
        self.left = n

    def readable(self) -> bool:
        return True

    def readinto(self, b: Any) -> int:
        n = min(len(b), self.left)
        b[:n] = b"\0" * n
        self.left -= n
        return n


def bomb_tar(size: int) -> bytes:
    """tar.gz con un `.mmdb` de ceros de `size` bytes descomprimido (comprime a casi nada)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        info = tarfile.TarInfo("x/GeoLite2-ASN.mmdb")
        info.size = size
        tf.addfile(info, ZeroReader(size))
    return buf.getvalue()


async def user_id() -> uuid.UUID:
    async with AsyncSession(get_engine()) as db:
        return (await db.scalars(select(User.id).limit(1))).one()


async def put_key(secret: str | None, source: str = "maxmind") -> None:
    if secret is None:
        return
    async with AsyncSession(get_engine()) as db:
        await keys.store_key(
            db, MASTER, source_id=source, secret=secret, created_by=await user_id()
        )
        await db.commit()


async def prepare(registry: DatasetRegistry, dataset_id: str = ASN) -> None:
    async with AsyncSession(get_engine()) as db:
        await registry.sync_rows(db)
        row = await db.get(Dataset, dataset_id)
        assert row is not None
        row.enabled = True
        await db.commit()


async def row_of(dataset_id: str = ASN) -> Dataset:
    async with AsyncSession(get_engine()) as db:
        found = await db.get(Dataset, dataset_id)
    assert found is not None
    return found


async def update_row(dataset_id: str = ASN, **values: Any) -> None:
    async with AsyncSession(get_engine()) as db:
        found = await db.get(Dataset, dataset_id)
        assert found is not None
        for k, v in values.items():
            setattr(found, k, v)
        await db.commit()


async def run(
    registry: DatasetRegistry,
    tmp: Path,
    setup: Callable[[respx.MockRouter], None] | None = None,
    *,
    dataset_id: str = ASN,
    now: datetime | None = None,
    **over: Any,
) -> Outcome:
    """Una actualización con `setup(mock)` para montar las rutas; sin red real."""
    over.setdefault("master_key", MASTER)
    over.setdefault("files_root", str(tmp / "files"))
    with respx.mock(assert_all_called=False) as mock:
        if setup is not None:
            setup(mock)
        return await refresh(
            deps(registry, tmp, contact_email="osint@ejemplo.es", **over),
            dataset_id,
            package_on=True,
            now=now or datetime.now(UTC),
        )


def serve(body: bytes, *, last_modified: str = LAST_MOD, status: int = 200) -> Callable[..., None]:
    def setup(mock: respx.MockRouter) -> None:
        mock.head(ASN_URL).respond(200, headers={"Last-Modified": last_modified})
        mock.get(ASN_URL).respond(status, content=body, headers={"Last-Modified": last_modified})

    return setup


def gen_files(tmp: Path) -> list[str]:
    root = tmp / "files"
    return sorted(str(p.relative_to(root)) for p in root.rglob("*.mmdb")) if root.exists() else []


async def lookup_asn(reader: Any, ip: str = "1.2.3.4") -> int | None:
    """AS de `ip`; None si el conjunto no tiene datos (sin datos o red sin registro)."""
    from rastro_sdk.datasets import DatasetNotReady

    try:
        rec = await reader.lookup(ASN, ip)
    except DatasetNotReady:
        return None
    return None if rec is None else int(rec["autonomous_system_number"])


def reader(registry: DatasetRegistry, tmp: Path, **kw: Any) -> Any:
    from rastro_api.core.datasets.reader import DbDatasets

    return DbDatasets(get_engine(), registry, [ASN], [ASN], files_root=str(tmp / "files"), **kw)


async def audit_dump() -> str:
    """Todo el registro de auditoría como texto (para buscar secretos)."""
    from rastro_api.db.models import AuditEntry

    async with AsyncSession(get_engine()) as db:
        rows = (await db.scalars(select(AuditEntry))).all()
    return "\n".join(f"{r.action}|{r.actor}|{r.target}|{r.details}" for r in rows)


async def audit_count(action: str) -> int:
    from rastro_api.db.models import AuditEntry

    async with AsyncSession(get_engine()) as db:
        rows = (await db.scalars(select(AuditEntry).where(AuditEntry.action == action))).all()
    return len(rows)


def secrets_in(text: str) -> list[str]:
    """Trozos de la clave (en claro y en Base64 de Basic) que aparecen en `text`."""
    import base64

    b64 = base64.b64encode(GOOD_KEY.encode()).decode()
    return [s for s in ("SUPERSECRETLICENSEKEY9876", b64, b64[:20]) if s in text]


def stray_files(tmp: Path) -> list[str]:
    """`evil.mmdb` fuera de la carpeta de ficheros (el miembro hostil escapó) o `/rastro-abs`."""
    found = [str(p) for p in tmp.parent.glob("evil.mmdb")]
    found += [str(p) for p in tmp.rglob("evil.mmdb")]
    return found + (["/rastro-abs"] if Path("/rastro-abs").exists() else [])
