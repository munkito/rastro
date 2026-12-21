"""Lo que necesitan los ejecutores de pasos: Redis, transforms, catálogo, clave maestra y la
bandeja de salida (lo que se hace tras confirmar)."""

from dataclasses import dataclass, field

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph.typeinfo import CatalogLike
from rastro_api.core.machines.events import Outbox
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.machine_models import MachineRun
from rastro_api.db.models import Case, User
from rastro_sdk.machines.model import MachineDef


@dataclass
class Deps:
    redis: Redis
    registry: TransformRegistry  # con los remotos del caso
    catalog: CatalogLike
    master: bytes
    out: Outbox = field(default_factory=Outbox)


@dataclass
class Ctx:
    """Una ejecución mientras se avanza: su fila (bloqueada), definición, autor y caso."""

    db: AsyncSession
    run: MachineRun
    defn: MachineDef
    user: User | None
    case: Case | None
    deps: Deps

    @property
    def author(self) -> str:
        return f"machine:{self.run.machine_ref}"
