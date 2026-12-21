"""Job `deliver_webhook` (F5 · E6; docs/api/F5.md §6.2): una entrega firmada de un webhook.

Va en su propio job para que un receptor lento no frene el barrido. Si falla, se vuelve a
encolar con espera creciente (30 s, 2 min y 10 min: 3 reintentos). La última entrega queda en la
fila del webhook (`last_status`, `last_error`, `last_at`); una entrega no se audita. Ni el
secreto ni la URL salen en los registros.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines import webhooks
from rastro_api.core.machines.notify import DELIVER_FUNCTION
from rastro_api.db.base import get_engine
from rastro_api.db.notification_models import NotificationWebhook
from rastro_api.logging_setup import log

DELAYS = (30, 120, 600)


async def deliver_webhook(
    ctx: dict[str, Any], delivery_id: str, webhook_id: str, event: str, body: str, attempt: int = 0
) -> str:
    wid = uuid.UUID(webhook_id)
    async with AsyncSession(get_engine()) as db:
        row = await db.get(NotificationWebhook, wid)
        if row is None or not row.enabled:
            return "dropped"
        url, secret = row.url, webhooks.get_secret(ctx["master"], row)
    now = datetime.now(UTC)
    result = await webhooks.post(
        url,
        secret,
        event,
        body.encode(),
        allow=ctx.get("allow", ()),
        timestamp=int(now.timestamp()),
    )
    async with AsyncSession(get_engine()) as db:
        row = await db.get(NotificationWebhook, wid)
        if row is not None:
            webhooks.record_result(row, result, now)
            await db.commit()
    if result.ok:
        return "ok"
    log.warning(
        "webhook.delivery_failed", webhook_id=webhook_id, status=result.status, attempt=attempt
    )
    if attempt < len(DELAYS):
        try:
            await ctx["redis"].enqueue_job(
                DELIVER_FUNCTION, delivery_id, webhook_id, event, body, attempt + 1,
                _job_id=f"wh:{delivery_id}:{attempt + 1}", _defer_by=DELAYS[attempt],
            )  # fmt: skip
        except (RedisError, OSError) as exc:
            log.warning("webhook.enqueue_failed", webhook_id=webhook_id, error=type(exc).__name__)
    return "failed"
