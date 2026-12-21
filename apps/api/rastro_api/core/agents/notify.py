"""Aviso `agent_request` en la campana (F7; docs/api/F7.md §2.3).

Solo ids, recuentos, el transform o la machine, los motivos y el nombre del token: nunca valores
de entidades ni el motivo que da el agente. Cuando la solicitud deja de estar pendiente (se
aprueba, se rechaza, falla, caduca o se cancela), su aviso se marca leído y se le añade
`status`, para que la campana no siga pidiendo una decisión que ya no cabe.
"""

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.agent_models import AgentRequest
from rastro_api.db.notification_models import Notification

KIND = "agent_request"


def payload(req: AgentRequest, token_name: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "request_id": str(req.id),
        "case_id": str(req.case_id),
        "graph_id": str(req.graph_id),
        "kind": req.kind,
        "entity_count": len(req.params.get("entity_ids", [])),
        "reasons": list(req.reasons),
        "token_name": token_name[:64],
        "expires_at": req.expires_at.isoformat(),
    }
    if req.kind == "transform":
        out["transform_id"] = req.params["transform_id"]
    else:
        out["machine_ref"] = req.params["machine_ref"]
    # nombre del transform o de la machine (del catálogo, no un dato de la investigación)
    out["transform_name"] = req.params.get("display_name")
    return out


def created(db: AsyncSession, req: AgentRequest, token_name: str) -> None:
    """El aviso de una solicitud pendiente, para su dueño (en la transacción en curso)."""
    db.add(Notification(user_id=req.user_id, kind=KIND, payload=payload(req, token_name)))


async def resolved(
    db: AsyncSession, user_id: uuid.UUID, request_ids: Iterable[uuid.UUID], status: str
) -> None:
    """Marca leídos los avisos de estas solicitudes del usuario y les pone su estado final."""
    ids = [str(i) for i in request_ids]
    if not ids:
        return
    await db.execute(
        update(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.kind == KIND,
            Notification.payload["request_id"].astext.in_(ids),
        )
        .values(
            read_at=func.coalesce(Notification.read_at, datetime.now(UTC)),
            payload=Notification.payload.op("||")(func.jsonb_build_object("status", status)),
        )
        .execution_options(synchronize_session=False)
    )
