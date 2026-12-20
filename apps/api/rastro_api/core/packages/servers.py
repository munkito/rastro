"""Servidores remotos que declara un paquete instalable (F6 · E5).

Se dan de alta como los de la administración (F6 · E3/E4), con `package_id` y **sin token**: el
admin lo pone después (`PATCH /api/admin/remote-servers/{id}`). El nombre lleva el paquete
delante (`<paquete>_...`), como los tipos llevan su espacio de nombres. Un `trx` trae su lista de
transforms (la que se escribiría a mano) y queda listo; un `rastro` publica su manifiesto y se lee
con «Leer manifiesto» cuando tenga token.
"""

import uuid
from collections.abc import Container
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.packages.errors import Rejected
from rastro_api.core.transforms.remote_servers import normalize_url
from rastro_api.core.transforms.trx_manifest import TrxListError, parse_trx_transforms
from rastro_api.db.remote_models import RemoteServer


def check_servers(
    pkg_id: str, declared: list[dict[str, Any]], catalog: Container[str]
) -> list[dict[str, Any]]:
    """Los servidores normalizados (`name`, `kind`, `url`, `manifest`). `Rejected` si no valen."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in declared:
        name = str(raw["name"])
        if not name.startswith(f"{pkg_id}_"):
            raise Rejected(
                422, "server_namespace", f"el servidor {name!r} debe empezar por {pkg_id}_"
            )
        if name in seen:
            raise Rejected(422, "server_duplicate", f"servidor {name!r} repetido")
        seen.add(name)
        try:
            url = normalize_url(str(raw["url"]))
        except ValueError as exc:
            raise Rejected(422, "server_url", f"servidor {name!r}: URL no válida ({exc})") from None
        manifest = None
        if raw["kind"] == "trx":
            if "transforms" not in raw:
                raise Rejected(422, "server_transforms", f"servidor TRX {name!r} sin transforms")
            try:
                manifest = parse_trx_transforms(raw["transforms"], catalog)
            except TrxListError as exc:
                raise Rejected(
                    422, "server_transforms", f"servidor {name!r}", {"problems": exc.problems[:50]}
                ) from None
        elif "transforms" in raw:
            raise Rejected(
                422,
                "server_transforms",
                f"servidor {name!r}: un servidor rastro publica su manifiesto; no lleva transforms",
            )
        out.append({"name": name, "kind": raw["kind"], "url": url, "manifest": manifest})
    return out


async def add_servers(
    db: AsyncSession, pkg_id: str, servers: list[dict[str, Any]], user_id: uuid.UUID
) -> list[RemoteServer]:
    names = [s["name"] for s in servers]
    if names:
        taken = (
            await db.scalars(select(RemoteServer.name).where(RemoteServer.name.in_(names)))
        ).all()
        if taken:
            raise Rejected(
                409, "server_name_taken", f"ya hay servidores con ese nombre: {sorted(taken)}"
            )
    rows = []
    now = datetime.now(UTC)
    for s in servers:
        row = RemoteServer(
            id=uuid.uuid4(),
            name=s["name"],
            kind=s["kind"],
            url=s["url"],
            token_enc="",  # sin token: lo pone el admin después de instalar
            enabled=True,
            created_by=user_id,
            package_id=pkg_id,
        )
        if s["manifest"] is not None:  # sin él, NULL de SQL (None sería el `null` de JSON)
            row.manifest, row.manifest_read_at = s["manifest"], now
        db.add(row)
        rows.append(row)
    return rows
