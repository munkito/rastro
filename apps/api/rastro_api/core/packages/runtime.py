"""Catálogo y registro en uso, recargados en caliente cuando cambia la generación (F6 · E5).

La API (`app.state`) y el worker (`ctx`) guardan un `CatalogRuntime`. Cada petición o job llama a
`refresh()`: como mucho una consulta cada `check_seconds` (2 s por defecto). Si la generación de
la BD no es la cargada, se leen los paquetes instalados, se copian a una carpeta temporal, se
carga el catálogo (núcleo + instalados) y se borra la carpeta (los iconos quedan en memoria).

Un job que ya empezó sigue con el catálogo y el transform que tomó al empezar; al escribir en el
grafo, `generation.check` detecta el cambio y el job recarga y descarta lo que ya no exista.

Un paquete instalado que deje de cargar (p. ej. tras actualizar `core`) no tumba el arranque: se
salta, se registra y sale en `broken` (y en la lista de paquetes de la administración).
"""

import asyncio
import time
from collections.abc import MutableMapping
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog import generation
from rastro_api.core.catalog.service import CatalogService, catalog_from_dirs, default_plugins_dir
from rastro_api.core.packages.stored import StoredPackage, load_installed, materialize
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.logging_setup import log
from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import discover_packages


def build_catalog(
    builtin_dirs: list[Path], packages: list[StoredPackage], gen: int | None
) -> tuple[CatalogService, dict[str, list[str]]]:
    """Catálogo del núcleo más los paquetes que carguen, y los problemas de los que no."""
    broken: dict[str, list[str]] = {}
    with TemporaryDirectory(prefix="rastro-pkgs-") as tmp:
        dirs = {p.id: materialize(p, Path(tmp)) for p in packages}
        try:
            service = catalog_from_dirs([*builtin_dirs, *dirs.values()], gen)
        except CatalogError:
            ok: list[Path] = []
            for pkg_id, d in dirs.items():
                try:
                    catalog_from_dirs([*builtin_dirs, *ok, d])
                    ok.append(d)
                except CatalogError as exc:
                    broken[pkg_id] = exc.problems[:50]
            service = catalog_from_dirs([*builtin_dirs, *ok], gen)
        service.preload_icons()
    for pkg_id, problems in broken.items():
        log.error("packages.broken", package=pkg_id, problems=problems[:5])
    return service, broken


class CatalogRuntime:
    def __init__(
        self,
        catalog: CatalogService,
        registry: TransformRegistry,
        *,
        plugins_dir: Path | str | None = None,
        check_seconds: float = 2.0,
    ) -> None:
        root = Path(plugins_dir) if plugins_dir else default_plugins_dir()
        self.builtin_dirs = discover_packages(root)
        self.builtin_ids = frozenset(catalog.packages)
        self.base_registry = registry
        self.catalog = catalog
        self.registry = registry
        self.generation: int | None = None
        self.broken: dict[str, list[str]] = {}
        # paquetes instalados cargados (sin los rotos): de ellos salen sus machines (F5)
        self.installed: list[StoredPackage] = []
        self.check_seconds = check_seconds
        self._checked = float("-inf")
        self._lock = asyncio.Lock()

    async def build(
        self, packages: list[StoredPackage], gen: int | None
    ) -> tuple[CatalogService, dict[str, list[str]]]:
        """Carga en un hilo: validar tipos e iconos es CPU y no debe parar el bucle."""
        return await asyncio.to_thread(build_catalog, self.builtin_dirs, packages, gen)

    async def refresh(self, *, force: bool = False) -> bool:
        """Recarga si la generación cambió. True si recargó."""
        if not force and time.monotonic() - self._checked < self.check_seconds:
            return False
        if not force and self._lock.locked():
            # otra petición ya recarga: se sigue con el catálogo cargado. Esperar el cerrojo con una
            # conexión ya cogida (una llamada MCP) agotaba el pool (check_full de F8)
            return False
        async with self._lock:
            async with AsyncSession(get_engine()) as db:
                gen = await generation.current(db)
                self._checked = time.monotonic()
                if gen == self.generation:
                    return False
                packages = await load_installed(db)
            catalog, broken = await self.build(packages, gen)
            self.catalog = catalog
            self.registry = self.base_registry.with_catalog(catalog)
            self.generation = gen
            self.broken = broken
            self.installed = [p for p in packages if p.id not in broken]
            log.info("catalog.reloaded", generation=gen, installed=[p.id for p in packages])
            return True


async def refresh_state(state: Any, *, force: bool = False) -> bool:
    """`app.state` de la API: recarga y cambia `catalog` y `transforms` si hizo falta. Si la BD
    no responde, se sigue con el catálogo cargado (se registra)."""
    rt: CatalogRuntime | None = getattr(state, "catalog_rt", None)
    if rt is None:
        return False
    try:
        changed = await rt.refresh(force=force)
    except Exception as exc:  # la BD caída no debe tumbar la petición: sigue el catálogo viejo
        log.warning("catalog.refresh_failed", error=type(exc).__name__)
        return False
    if changed:
        state.catalog = rt.catalog
        state.transforms = rt.registry
    return changed


async def refresh_ctx(ctx: MutableMapping[str, Any], *, force: bool = False) -> bool:
    """Igual para el `ctx` del worker (`catalog` y `registry`)."""
    rt: CatalogRuntime | None = ctx.get("catalog_rt")
    if rt is None:
        return False
    try:
        changed = await rt.refresh(force=force)
    except Exception as exc:
        log.warning("catalog.refresh_failed", error=type(exc).__name__)
        return False
    if changed:
        ctx["catalog"] = rt.catalog
        ctx["registry"] = rt.registry
    return changed
