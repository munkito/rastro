"""Transforms instalados (de todos los paquetes) y cuáles están activos.

Se cargan una vez al arrancar, como el catálogo. Qué está activo se lee de la BD en cada consulta:
un paquete sin fila en `packages` sigue su `enabled_by_default`; un transform sin fila en
`transform_settings` está activo si su paquete lo está.
"""

import copy
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import CatalogService, default_plugins_dir
from rastro_api.db.transform_models import PackageState, TransformSettings
from rastro_api.logging_setup import log
from rastro_sdk import TransformSpec
from rastro_sdk.details_spec import EntityFact, entity_facts, match_problem
from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import discover_packages, load_manifest
from rastro_sdk.transforms_loader import load_transforms


class TransformRegistry:
    def __init__(
        self,
        catalog: CatalogService,
        packages: Iterable[tuple[str, bool, list[TransformSpec]]],
    ) -> None:
        self._catalog = catalog
        self._specs: dict[str, TransformSpec] = {}
        self._package_of: dict[str, str] = {}
        self.package_defaults: dict[str, bool] = {}
        # id de paquete -> {"name", "version", "sources"} (lo rellena `load_registry`)
        self.package_info: dict[str, dict[str, Any]] = {}
        for pkg_id, default, specs in packages:
            self.package_defaults[pkg_id] = default
            for s in specs:
                self._specs[s.id] = s
                self._package_of[s.id] = pkg_id

    def __len__(self) -> int:
        return len(self._specs)

    def with_catalog(self, catalog: CatalogService) -> "TransformRegistry":
        """Los mismos transforms sobre otro catálogo (recarga de paquetes, F6 · E5). No se
        vuelven a importar: un paquete instalable no trae código."""
        out = copy.copy(self)
        out._catalog = catalog
        return out

    def get(self, transform_id: str) -> TransformSpec | None:
        return self._specs.get(transform_id)

    def package_of(self, transform_id: str) -> str:
        return self._package_of[transform_id]

    def all(self) -> list[TransformSpec]:
        return sorted(self._specs.values(), key=lambda s: (s.transform_set, s.id))

    def applies(self, spec: TransformSpec, type_id: str) -> bool:
        """Un transform sobre DNSName aplica a MXRecord (herencia del catálogo, F1-03)."""
        return any(self._catalog.transform_applies(i, type_id) for i in spec.inputs)

    def applicable(self, type_id: str, enabled: set[str]) -> list[TransformSpec]:
        return [s for s in self.all() if s.id in enabled and self.applies(s, type_id)]

    async def enabled_packages(self, db: AsyncSession) -> set[str]:
        """Paquetes con transforms que están activados (fila en `packages` o su defecto)."""
        rows = dict((await db.execute(select(PackageState.id, PackageState.enabled))).all())
        return {p for p, default in self.package_defaults.items() if rows.get(p, default)}

    async def enabled_ids(self, db: AsyncSession) -> set[str]:
        pkgs = await self.enabled_packages(db)
        tr_rows = dict(
            (
                await db.execute(select(TransformSettings.transform_id, TransformSettings.enabled))
            ).all()
        )
        out = set()
        for tid, pkg in self._package_of.items():
            if pkg in pkgs and tr_rows.get(tid, True):
                out.add(tid)
        return out


def fact_problems(pkg_id: str, facts: list[EntityFact], catalog: CatalogService) -> list[str]:
    """Lo que el núcleo vuelve a comprobar al cargar (`rastro-sdk verify` lo hace entero): los
    tipos existen y `match` es del subconjunto seguro."""
    out = []
    for f in facts:
        neighbors = f.data.get("neighbors") or {}
        for t in [f.type, *neighbors.get("types", [])]:
            if t not in catalog:
                out.append(f"{pkg_id}: entity_details/{f.type}/{f.id}: tipo desconocido {t}")
        if "match" in neighbors and (why := match_problem(str(neighbors["match"]))):
            out.append(f"{pkg_id}: entity_details/{f.type}/{f.id}: neighbors.match: {why}")
    return out


def load_registry(
    catalog: CatalogService, plugins_dir: Path | str | None = None
) -> TransformRegistry:
    """Importa los transforms de todos los paquetes. Lanza `CatalogError` si alguno no valida."""
    root = Path(plugins_dir) if plugins_dir else default_plugins_dir()
    packages = []
    info: dict[str, dict[str, Any]] = {}
    for d in discover_packages(root):
        pkg = load_manifest(d)
        specs = load_transforms(pkg)
        unknown = [
            f"{s.id}: {t}" for s in specs for t in (*s.inputs, *s.outputs) if t not in catalog
        ]
        if unknown:
            raise CatalogError([f"tipo de entidad desconocido en {u}" for u in unknown])
        facts = entity_facts(pkg)
        if bad := fact_problems(pkg.id, facts, catalog):
            raise CatalogError(bad)
        info[pkg.id] = {
            "name": str(pkg.manifest.get("name", pkg.id)),
            "version": pkg.version,
            # F6b-2 (D2): condiciones que se aceptan al activar un paquete apagado por defecto
            "disclaimer": pkg.manifest.get("disclaimer"),
            "sources": [str(x["id"]) for x in pkg.manifest.get("sources", []) if "id" in x],
            # F6b-1: la entrada entera (atribución, User-Agent, límites por fuente)
            "source_meta": {
                str(x["id"]): dict(x) for x in pkg.manifest.get("sources", []) if "id" in x
            },
            # F6c (ADR 0018): datos que muestra el panel de detalle por tipo
            "entity_facts": facts,
        }
        packages.append((pkg.id, bool(pkg.manifest.get("enabled_by_default", True)), specs))
    registry = TransformRegistry(catalog, packages)
    registry.package_info = info
    log.info("transforms.loaded", transforms=len(registry))
    return registry
