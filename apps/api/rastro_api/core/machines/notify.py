"""Canales de aviso de las programaciones (F5-PLAN §1.7; docs/api/F5.md §6).

Hoy hay dos: en la aplicación (`notifications`, solo para el autor de la programación) y el
webhook que la programación elija. El correo queda pendiente: sería otro canal aquí.

Un aviso lleva solo ids, recuentos, motivos y enlaces: nunca valores de entidades ni nombres de
caso o de grafo. El webhook se entrega fuera de la transacción, en el job `deliver_webhook`:
`send` devuelve las entregas y quien llama las encola tras confirmar (`enqueue`).
"""

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.machine_models import MachineSchedule
from rastro_api.db.notification_models import Notification, NotificationWebhook
from rastro_api.logging_setup import log
from rastro_api.settings import get_settings

DELIVER_FUNCTION = "deliver_webhook"
EVENTS = {"schedule_diff": "schedule.diff", "schedule_skipped": "schedule.skipped",
          "schedule_stopped": "schedule.stopped",
          "schedule_machine_changed": "schedule.machine_changed"}  # fmt: skip


@dataclass(frozen=True)
class Delivery:
    """Una entrega pendiente de un webhook. `body` es el JSON exacto que se firma."""

    delivery_id: str
    webhook_id: str
    event: str
    body: str


def iso(at: datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")


def links(case_id: uuid.UUID, graph_id: uuid.UUID, run_id: uuid.UUID | None) -> dict[str, str]:
    base = get_settings().public_url.rstrip("/")
    graph = f"{base}/cases/{case_id}/graphs/{graph_id}"
    out = {"graph": graph}
    if run_id is not None:
        out["run"] = f"{graph}?machine_run={run_id}"
    return out


def body(event: str, at: datetime, **fields: Any) -> str:
    """El cuerpo del webhook, en JSON compacto y con las claves ordenadas."""
    data = {"event": event, **{k: v for k, v in fields.items() if v is not None}, "at": iso(at)}
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def payload(
    sched: MachineSchedule,
    case_id: uuid.UUID,
    *,
    run_id: uuid.UUID | None = None,
    counts: dict[str, int] | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "graph_id": str(sched.graph_id), "case_id": str(case_id),
        "schedule_id": str(sched.id), "machine_ref": sched.machine_ref,
    }  # fmt: skip
    if run_id is not None:
        out["machine_run_id"] = str(run_id)
    if counts is not None:
        out["counts"] = dict(counts)
    if reason is not None:
        out["reason"] = reason
    return out


async def send(
    db: AsyncSession,
    sched: MachineSchedule,
    kind: str,
    *,
    case_id: uuid.UUID,
    at: datetime,
    run_id: uuid.UUID | None = None,
    counts: dict[str, int] | None = None,
    reason: str | None = None,
) -> list[Delivery]:
    """Aviso en la aplicación al autor y, si la programación tiene webhook activo, su entrega."""
    data = payload(sched, case_id, run_id=run_id, counts=counts, reason=reason)
    db.add(Notification(user_id=sched.created_by, kind=kind, payload=data))
    if sched.webhook_id is None:
        return []
    hook = await db.get(NotificationWebhook, sched.webhook_id)
    if hook is None or not hook.enabled:
        return []
    event = EVENTS[kind]
    text = body(
        event, at, schedule_id=data["schedule_id"], graph_id=data["graph_id"],
        machine_ref=sched.machine_ref, machine_run_id=data.get("machine_run_id"),
        counts=counts, reason=reason, links=links(case_id, sched.graph_id, run_id),
    )  # fmt: skip
    return [Delivery(str(uuid.uuid4()), str(hook.id), event, text)]


async def enqueue(pool: Any, deliveries: list[Delivery]) -> None:
    """Tras confirmar: un job por entrega (el primer intento, sin espera)."""
    enqueue_job = getattr(pool, "enqueue_job", None)
    for d in deliveries:
        if enqueue_job is None:
            log.warning("webhook.enqueue_unavailable", webhook_id=d.webhook_id)
            return
        try:
            await enqueue_job(
                DELIVER_FUNCTION, d.delivery_id, d.webhook_id, d.event, d.body, 0,
                _job_id=f"wh:{d.delivery_id}:0",
            )  # fmt: skip
        except (RedisError, OSError) as exc:
            log.warning("webhook.enqueue_failed", webhook_id=d.webhook_id, error=type(exc).__name__)
