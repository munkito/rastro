"""Modelos de F6 · E5: paquetes instalados desde la web y generación del catálogo.

Los ficheros de un paquete (ya revisados) se guardan en la BD para que la API y el worker los
compartan sin un volumen común. `catalog_state` tiene una sola fila: su `generation` sube con
cada instalación o desinstalación y es lo que la API y el worker comparan para recargar.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from rastro_api.db.base import Base

PACKAGE_SOURCES = ("upload", "url")
_TS = DateTime(timezone=True)


class InstalledPackage(Base):
    """Un paquete instalado por un admin. `signer` es la huella de la clave que lo firmó (None:
    instalado sin firma); `terms_sha256`, el hash de los términos que aceptó (None: no tenía)."""

    __tablename__ = "installed_packages"
    __table_args__ = (
        CheckConstraint("source IN ('upload', 'url')", name="ck_installed_packages_source"),
        CheckConstraint("id ~ '^[a-z][a-z0-9_]{0,31}$'", name="ck_installed_packages_id"),
        Index("ix_installed_packages_installed_by", "installed_by"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    signer: Mapped[str | None] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(8), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(2048))
    terms_sha256: Mapped[str | None] = mapped_column(String(64))
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # tipos de entidad del paquete: los que impiden desinstalarlo si hay entidades suyas
    type_ids: Mapped[list[str]] = mapped_column(ARRAY(String(100)), nullable=False)
    installed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    installed_at: Mapped[datetime] = mapped_column(_TS, server_default=func.now(), nullable=False)


class InstalledPackageFile(Base):
    """Un fichero (permitido y revisado) de un paquete instalado."""

    __tablename__ = "installed_package_files"
    package_id: Mapped[str] = mapped_column(
        ForeignKey("installed_packages.id", ondelete="CASCADE"), primary_key=True
    )
    path: Mapped[str] = mapped_column(String(255), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class CatalogState(Base):
    """Una sola fila (id = 1). `generation` sube al instalar o desinstalar un paquete."""

    __tablename__ = "catalog_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_catalog_state_single"),)
    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    generation: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
