"""Registro de machines (F5-PLAN §1.1, SYSTEM_DESIGN §2.13): junta tres fuentes.

- `plugins/*/machines/*.yaml`, leídas al arrancar;
- las de los paquetes instalados, que se releen cuando cambia la generación del catálogo
  (`CatalogRuntime.installed`, sin los paquetes rotos);
- las propias de la BD (`machines`, ref `custom.<uuid>`), leídas en cada consulta.

Una machine de paquete se identifica por su `id` (`<paquete>.<nombre>`), que es estable al
reinstalar. Una que no carga se salta y se registra (las de disco ya las comprueba
`rastro-sdk verify` en CI; las instaladas, la instalación). La disponibilidad no se guarda: se
calcula en cada consulta contra los transforms de ese momento (`validation.check`).
"""

import asyncio
import re
import uuid
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.core.packages.runtime import CatalogRuntime
from rastro_api.core.packages.stored import StoredPackage
from rastro_api.db.machine_models import Machine
from rastro_api.logging_setup import log
from rastro_sdk.loader import discover_packages, load_manifest
from rastro_sdk.machines.load import CUSTOM_SOURCE, load_machine
from rastro_sdk.machines.model import MachineDef, MachineError, Problem

CUSTOM_PREFIX = f"{CUSTOM_SOURCE}."
MACHINE_FILE = re.compile(r"^machines/[a-z0-9][a-z0-9_-]*\.yaml$")


@dataclass(frozen=True)
class MachineEntry:
    """Una machine del registro. `defn` es `None` si su YAML ya no carga (una propia guardada
    con un contrato anterior): `load_problems` dice por qué y no está disponible."""

    ref: str
    yaml: str
    defn: MachineDef | None
    package: str | None = None  # None: propia
    row: Machine | None = None  # solo las propias
    load_problems: list[Problem] = field(default_factory=list)

    @property
    def custom(self) -> bool:
        return self.row is not None

    @property
    def display_name(self) -> str:
        if self.defn is not None:
            return self.defn.display_name
        return self.row.name if self.row is not None else self.ref


def custom_ref(machine_id: uuid.UUID) -> str:
    return f"{CUSTOM_PREFIX}{machine_id}"


def parse_custom_ref(ref: str) -> uuid.UUID | None:
    if not ref.startswith(CUSTOM_PREFIX):
        return None
    try:
        return uuid.UUID(ref[len(CUSTOM_PREFIX) :])
    except ValueError:
        return None


_LOADED_MAX = 1024
# Resultado de cargar el YAML de una propia, por (id, versión, hash del YAML): listar no vuelve a
# analizar hasta 500 documentos de 64 KiB en cada petición. El caché vive en el proceso, así que
# un despliegue con otro contrato empieza vacío y lo que sale es lo mismo que sin caché.
_loaded: OrderedDict[tuple[uuid.UUID, int, int], tuple[MachineDef | None, list[Problem]]] = (
    OrderedDict()
)


def custom_entry(row: Machine) -> MachineEntry:
    ref = custom_ref(row.id)
    key = (row.id, row.version, hash(row.yaml))
    hit = _loaded.get(key)
    if hit is None:
        try:
            hit = (load_machine(row.yaml, source=CUSTOM_SOURCE), [])
        except MachineError as exc:
            hit = (None, exc.problems)
        _loaded[key] = hit
        while len(_loaded) > _LOADED_MAX:
            _loaded.popitem(last=False)
    else:
        _loaded.move_to_end(key)
    defn, problems = hit
    return MachineEntry(ref, row.yaml, defn, row=row, load_problems=list(problems))


def _package_entries(
    pkg_id: str, files: Iterable[tuple[str, bytes]], where: str
) -> dict[str, MachineEntry]:
    out: dict[str, MachineEntry] = {}
    if pkg_id == CUSTOM_SOURCE:  # espacio de nombres de las propias
        log.error("machines.package_reserved", package=pkg_id, where=where)
        return out
    for name, data in sorted(files):
        try:
            defn = load_machine(data, source=pkg_id)
        except MachineError as exc:
            log.error("machines.load_failed", file=f"{where}/{name}", problems=str(exc)[:500])
            continue
        if defn.id in out:
            log.error("machines.duplicate_id", file=f"{where}/{name}", id=defn.id)
            continue
        out[defn.id] = MachineEntry(defn.id, data.decode("utf-8"), defn, package=pkg_id)
    return out


def load_disk_machines(plugins_dir: Path | str | None) -> dict[str, MachineEntry]:
    """Las machines de `plugins/*/machines/*.yaml`."""
    root = Path(plugins_dir) if plugins_dir else default_plugins_dir()
    out: dict[str, MachineEntry] = {}
    for d in discover_packages(root):
        folder = d / "machines"
        if not folder.is_dir():
            continue
        pkg_id = load_manifest(d).id
        files = [
            (f"machines/{p.name}", p.read_bytes())
            for p in folder.iterdir()
            if p.is_file() and MACHINE_FILE.match(f"machines/{p.name}")
        ]
        out.update(_package_entries(pkg_id, files, str(d)))
    return out


def installed_machines(packages: Iterable[StoredPackage]) -> dict[str, MachineEntry]:
    out: dict[str, MachineEntry] = {}
    for pkg in packages:
        files = [(n, d) for n, d in pkg.files.items() if MACHINE_FILE.match(n)]
        out.update(_package_entries(pkg.id, files, f"installed:{pkg.id}"))
    return out


def _sort_key(entry: MachineEntry) -> tuple[str, str]:
    return entry.display_name.casefold(), entry.ref


class MachineRegistry:
    """Machines de paquete en memoria (recargadas con la generación) y propias de la BD."""

    def __init__(
        self, *, plugins_dir: Path | str | None = None, runtime: CatalogRuntime | None = None
    ) -> None:
        self.disk = load_disk_machines(plugins_dir)
        self.runtime = runtime
        self._generation: int | None = None
        self._installed: dict[str, MachineEntry] = {}
        log.info("machines.loaded", machines=len(self.disk))

    def packaged(self) -> dict[str, MachineEntry]:
        """Las de paquete (disco e instaladas). Si el catálogo cambió de generación desde la
        última vez, relee las de los paquetes instalados."""
        rt = self.runtime
        if rt is not None and rt.generation != self._generation:
            self._installed = installed_machines(rt.installed)
            self._generation = rt.generation
        # una de disco gana a una instalada con el mismo id (no debería pasar: el id del paquete
        # instalado no puede ser el de uno del núcleo)
        return {**self._installed, **self.disk}

    async def get(self, db: AsyncSession, ref: str) -> MachineEntry | None:
        machine_id = parse_custom_ref(ref)
        if machine_id is None:
            return self.packaged().get(ref)
        row = await db.get(Machine, machine_id)
        return await asyncio.to_thread(custom_entry, row) if row is not None else None

    async def page(self, db: AsyncSession, *, limit: int, offset: int) -> list[MachineEntry]:
        """Las de paquete primero y después las propias, cada grupo por nombre."""
        packaged = sorted(self.packaged().values(), key=_sort_key)
        out = packaged[offset : offset + limit]
        rest, skip = limit - len(out), max(0, offset - len(packaged))
        if rest > 0:
            rows = await db.scalars(
                select(Machine)
                .order_by(func.lower(Machine.name), Machine.id)
                .offset(skip)
                .limit(rest)
            )
            loaded = rows.all()
            out += await asyncio.to_thread(lambda: [custom_entry(r) for r in loaded])
        return out
