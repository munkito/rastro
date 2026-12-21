"""Interruptores de la automatización (F5-17; docs/api/F5.md §4.1) y contadores de triggers en
Redis.

- Lo efectivo: las variables de entorno (`RASTRO_MACHINE_TRIGGERS`, `RASTRO_MACHINE_SCHEDULES`)
  mandan sobre la fila de `machine_settings` (id = 1; sin fila, todo encendido). El tope por grafo
  y hora es el de la fila o, si es `null`, el de `RASTRO_TRIGGER_MAX_PER_HOUR`.
- Se leen en cada barrido: apagar y encender no pide reiniciar.
- `OFF_KEY` marca que los triggers estuvieron apagados: al encenderlos, el barrido solo retoma la
  última hora (`RESUME_WINDOW`) y descarta lo anterior con aviso.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.machine_models import MachineSettings
from rastro_api.settings import Settings

SETTINGS_ID = 1
OFF_KEY = "machine_triggers:off_since"
RESUME_WINDOW = timedelta(hours=1)
LAG_LIMIT = timedelta(hours=24)
HOUR = 3600

# KEYS: contador de la hora. ARGV: cuántas se piden, tope, ttl. Devuelve cuántas caben.
_TAKE = """
local want = tonumber(ARGV[1])
local used = tonumber(redis.call('GET', KEYS[1]) or '0')
local take = math.max(0, math.min(want, tonumber(ARGV[2]) - used))
if take > 0 then
  redis.call('INCRBY', KEYS[1], take)
  redis.call('EXPIRE', KEYS[1], ARGV[3])
end
return take
"""


@dataclass(frozen=True)
class Effective:
    triggers: bool
    schedules: bool
    per_hour: int


def effective(row: MachineSettings | None, env: Settings) -> Effective:
    triggers = row.triggers_enabled if row is not None else True
    schedules = row.schedules_enabled if row is not None else True
    cap = row.triggers_per_graph_hour if row is not None else None
    return Effective(
        triggers=env.machine_triggers and triggers,
        schedules=env.machine_schedules and schedules,
        per_hour=cap if cap is not None else env.trigger_max_per_hour,
    )


async def load(db: AsyncSession) -> MachineSettings | None:
    return await db.get(MachineSettings, SETTINGS_ID)


def settings_out(row: MachineSettings | None, env: Settings) -> dict[str, Any]:
    eff = effective(row, env)
    return {
        "triggers_enabled": row.triggers_enabled if row is not None else True,
        "triggers_per_graph_hour": row.triggers_per_graph_hour if row is not None else None,
        "schedules_enabled": row.schedules_enabled if row is not None else True,
        "env": {
            "triggers": env.machine_triggers,
            "schedules": env.machine_schedules,
            "triggers_per_graph_hour": env.trigger_max_per_hour,
        },
        "effective": {
            "triggers": eff.triggers,
            "schedules": eff.schedules,
            "triggers_per_graph_hour": eff.per_hour,
        },
        "updated_by": row.updated_by if row is not None else None,
        "updated_at": row.updated_at.isoformat() if row is not None else None,
    }


async def mark_off(redis: Redis) -> None:
    """Los triggers están apagados: al encenderlos se retoma solo la última hora."""
    await redis.set(OFF_KEY, datetime.now(UTC).isoformat(), nx=True)


async def was_off(redis: Redis) -> bool:
    return bool(await redis.exists(OFF_KEY))


async def clear_off(redis: Redis) -> None:
    await redis.delete(OFF_KEY)


def _hour_key(graph_id: uuid.UUID, now: datetime) -> str:
    return f"trigger_rate:{graph_id}:{now.astimezone(UTC):%Y%m%d%H}"


async def take_budget(redis: Redis, graph_id: uuid.UUID, want: int, cap: int) -> int:
    """Reserva hasta `want` entradas del tope del grafo en esta hora (de reloj, UTC)."""
    if want <= 0:
        return 0
    key = _hour_key(graph_id, datetime.now(UTC))
    took = await redis.eval(_TAKE, 1, key, str(want), str(cap), str(2 * HOUR))  # type: ignore[misc]
    return int(took)


async def first_throttle(redis: Redis, graph_id: uuid.UUID) -> bool:
    """Verdadero la primera vez en la hora que el grafo pasa del tope (aviso una vez por hora)."""
    return bool(await redis.set(f"trigger_throttled:{graph_id}", "1", nx=True, ex=HOUR))
