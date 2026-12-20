"""Transforms remotos en el registro (F6 · E3, docs/api/remotos.md).

El registro de transforms locales se carga al arrancar; los remotos salen de la BD (manifiesto
guardado de cada servidor activo) en cada consulta. `with_remotes` devuelve un registro que suma
los dos, con la misma interfaz: la API lo usa para listar y lanzar, y el worker para ejecutar
(con el token descifrado y el `case_id_hash` del caso). Los servidores TRX (F6 · E4) entran igual,
con su lista de transforms escrita a mano y `trx_run` como `func`. Un remoto se llama
`remote.<servidor>.<id>`; si choca con un id local, gana el local.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidTag
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.remote_run import case_id_hash, make_runner
from rastro_api.core.transforms.remote_tokens import decrypt_token
from rastro_api.core.transforms.trx_run import make_trx_runner
from rastro_api.db.remote_models import RemoteServer
from rastro_api.db.transform_models import TransformSettings
from rastro_api.logging_setup import log
from rastro_sdk import TransformSpec
from rastro_sdk.transform import TransformFunc

PREFIX = "remote."
# Caché de los remotos: 1 h (no 24 h como los locales). El servidor puede cambiar su lógica sin
# cambiar de versión y quien lo administra no es Rastro; el admin puede cambiarlo por transform.
REMOTE_CACHE_TTL = 3600
UNDECRYPTABLE = "no se pudo descifrar el token del servidor remoto"


@dataclass(frozen=True)
class RemoteSpec(TransformSpec):
    """Un `TransformSpec` que se ejecuta en un servidor remoto."""

    server: str = ""
    remote_id: str = ""


def is_remote(spec: TransformSpec | None) -> bool:
    return isinstance(spec, RemoteSpec)


def remote_fields(spec: TransformSpec) -> dict[str, Any]:
    """Para las listas de la API: `remote` y `server` (None si es local)."""
    return {
        "remote": is_remote(spec),
        "server": spec.server if isinstance(spec, RemoteSpec) else None,
    }


def remote_transform_id(server: str, remote_id: str) -> str:
    return f"{PREFIX}{server}.{remote_id}"


def server_of(transform_id: str) -> str | None:
    """`remote.ejemplo.x` → `ejemplo`; None si no tiene esa forma."""
    if not transform_id.startswith(PREFIX):
        return None
    server, sep, _ = transform_id[len(PREFIX) :].partition(".")
    return server if sep and server else None


def build_specs(
    server: str,
    manifest: dict[str, Any],
    known: Any,
    func_for: Any,
) -> list[RemoteSpec]:
    """Specs del manifiesto guardado. Se salta el transform cuyo tipo ya no esté en el catálogo
    (un paquete desinstalado después de leer el manifiesto). `func_for(t)` da su `func`."""
    out = []
    for t in manifest.get("transforms", []):
        if any(x not in known for x in (*t["input"], *t["outputs"])):
            continue
        func: TransformFunc = func_for(t)
        out.append(
            RemoteSpec(
                id=remote_transform_id(server, t["id"]),
                version=t["version"],
                inputs=tuple(t["input"]),
                outputs=tuple(t["outputs"]),
                display_name=t["display_name"],
                description=t["description"],
                source=f"Remoto: {server}",
                settings={k: dict(v) for k, v in t["settings"].items()},
                requires_api_key=None,
                optional_api_key=None,
                disclaimer=None,
                rate_limit=None,
                personal_data=bool(t["personal_data"]),
                active=bool(t["active"]),
                timeout=float(t["timeout"]),
                cache_ttl=REMOTE_CACHE_TTL,
                transform_set=f"{PREFIX}{server}",
                func=func,
                server=server,
                remote_id=t["id"],
            )
        )
    return out


class CombinedRegistry(TransformRegistry):
    """Registro local más los remotos de la BD (misma interfaz que `TransformRegistry`)."""

    def __init__(self, base: TransformRegistry, remotes: list[RemoteSpec]) -> None:
        # sin `super().__init__`: se comparte el estado del registro base, que no se modifica
        self._base = base
        self._catalog = base._catalog
        self._specs = dict(base._specs)
        self._package_of = base._package_of
        self.package_defaults = base.package_defaults
        self.package_info = base.package_info
        self._remote: dict[str, RemoteSpec] = {}
        for spec in remotes:
            if spec.id in self._specs:
                log.warning("transforms.remote_collision", transform_id=spec.id)
                continue
            self._specs[spec.id] = spec
            self._remote[spec.id] = spec

    def package_of(self, transform_id: str) -> str:
        spec = self._remote.get(transform_id)
        return spec.transform_set if spec else self._base.package_of(transform_id)

    async def enabled_ids(self, db: AsyncSession) -> set[str]:
        out = await self._base.enabled_ids(db)
        if self._remote:
            rows = dict(
                (
                    await db.execute(
                        select(TransformSettings.transform_id, TransformSettings.enabled).where(
                            TransformSettings.transform_id.in_(list(self._remote))
                        )
                    )
                ).all()
            )
            out |= {tid for tid in self._remote if rows.get(tid, True)}
        return out


async def with_remotes(
    db: AsyncSession,
    base: TransformRegistry,
    *,
    master: bytes | None = None,
    case_id: uuid.UUID | None = None,
    only: str | None = None,
) -> TransformRegistry:
    """El registro con los transforms de los servidores remotos activos.

    Con `master` y `case_id` (worker), cada `func` lleva el token descifrado y el `case_id_hash`;
    sin ellos (API), la `func` no se puede ejecutar. `only` limita a ese id de transform (el
    worker solo descifra el token del servidor que necesita).
    """
    stmt = select(RemoteServer).where(
        RemoteServer.enabled.is_(True),
        RemoteServer.kind.in_(("rastro", "trx")),
        RemoteServer.manifest.is_not(None),
    )
    if only is not None:
        server = server_of(only)
        if server is None:
            return base
        stmt = stmt.where(RemoteServer.name == server)
    rows = (await db.scalars(stmt.order_by(RemoteServer.name))).all()
    if not rows:
        return base
    case_hash = case_id_hash(master, case_id) if master and case_id else None
    specs: list[RemoteSpec] = []
    for row in rows:
        token, token_error = None, None
        if master is not None and case_id is not None and row.token_enc:
            try:
                token = decrypt_token(master, row)
            except (InvalidTag, ValueError):
                token_error = UNDECRYPTABLE
                log.warning("transforms.remote_token_undecryptable", server=row.name)

        def func_for(
            t: dict[str, Any], row: RemoteServer = row, tok: Any = token, err: Any = token_error
        ) -> TransformFunc:
            if row.kind == "trx":
                return make_trx_runner(
                    base_url=row.url,
                    trx_name=t["trx_name"],
                    token=tok,
                    ready=case_hash is not None,
                    outputs=tuple(t["outputs"]),
                    catalog=base._catalog,
                    token_error=err,
                )
            return make_runner(
                base_url=row.url,
                remote_id=t["id"],
                token=tok,
                case_hash=case_hash,
                outputs=tuple(t["outputs"]),
                token_error=err,
            )

        assert row.manifest is not None
        specs += build_specs(row.name, row.manifest, base._catalog, func_for)
    return CombinedRegistry(base, specs)
