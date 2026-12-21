"""Apoyo de las pruebas adversariales de programaciones, diff, avisos y webhooks (F5 · E6).

Solo usa lo que dan los documentos y las fixtures del proyecto (nada de la implementación)."""

import asyncio
import base64
import hashlib
import hmac
import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import Entity
from rastro_api.db.machine_models import MachineRun, MachineSchedule
from rastro_api.main import app
from rastro_api.routers.common import master_key
from rastro_worker import schedule_tick
from rastro_worker.webhook_job import deliver_webhook
from tests.conftest import Client
from tests.machine_run_fixtures import JOBS, drain, wctx
from tests.schedule_fixtures import Clock, Request, Watch, schedule_body

JOBS["deliver_webhook"] = deliver_webhook
SECRET_RE = re.compile(r"^[A-Za-z0-9_-]{43}=?$")
LOCAL = ("127.0.0.1/32",)


def ctx_for(w: Watch, clock: Clock) -> dict[str, Any]:
    return {**wctx(w.reg), "clock": clock, "allow": LOCAL, "machines": app.state.machines}


def job_ctx(allow: tuple[str, ...] = LOCAL) -> dict[str, Any]:
    return {"redis": app.state.arq, "master": master_key(), "allow": allow}


async def mk_hook(admin: Client, url: str, name: str = "SOC", **kw: Any) -> dict[str, Any]:
    r = await admin.post("/api/admin/webhooks", json={"name": name, "url": url, **kw})
    assert r.status_code == 201, r.text
    body: dict[str, Any] = r.json()
    return body


async def mk_sched(client: Client, gid: str, ref: str, ids: list[str], **over: Any) -> Any:
    r = await client.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids, **over))
    assert r.status_code == 201, r.text
    return r.json()


async def sched_row(sid: str) -> MachineSchedule:
    async with AsyncSession(get_engine()) as db:
        s = await db.get(MachineSchedule, uuid.UUID(sid))
        assert s is not None
        return s


async def set_sched(sid: str, **values: Any) -> None:
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(MachineSchedule).where(MachineSchedule.id == uuid.UUID(sid)).values(**values)
        )
        await db.commit()


async def runs_of(sid: str) -> list[MachineRun]:
    async with AsyncSession(get_engine()) as db:
        rows = await db.scalars(
            select(MachineRun)
            .where(MachineRun.schedule_id == uuid.UUID(sid))
            .order_by(MachineRun.created_at)
        )
        return list(rows.all())


async def entity_props(gid: str, value: str) -> dict[str, Any] | None:
    async with AsyncSession(get_engine()) as db:
        e: Entity | None = await db.scalar(
            select(Entity).where(Entity.graph_id == uuid.UUID(gid), Entity.value == value)
        )
        return None if e is None else dict(e.properties)


async def cycle(ctx: dict[str, Any]) -> None:
    """Un barrido completo: lanza lo vencido, corre los jobs y cierra las ejecuciones."""
    await schedule_tick.run(ctx)
    await drain(ctx)
    await schedule_tick.run(ctx)
    await drain(ctx)


async def notices(client: Client, **params: Any) -> list[dict[str, Any]]:
    r = await client.get("/api/notifications", params={"limit": 100, **params})
    assert r.status_code == 200, r.text
    items: list[dict[str, Any]] = r.json()["items"]
    return items


def signature_ok(secret: str, req: Request) -> bool:
    ts = req.head["x-rastro-timestamp"]
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + req.body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(req.head.get("x-rastro-signature", ""), f"sha256={mac}")


def secret_bytes(secret: str) -> bytes:
    return base64.urlsafe_b64decode(secret + "=" * (-len(secret) % 4))


def canonical(raw: bytes) -> bool:
    """El cuerpo es JSON compacto con las claves ordenadas (F5.md §6.2)."""
    return json.dumps(json.loads(raw), sort_keys=True, separators=(",", ":")).encode() == raw


class Raw:
    """Servidor HTTP/1.1 de 127.0.0.1 con respuesta a medida (estado, cabeceras y cuerpo)."""

    def __init__(
        self, status: int = 200, headers: dict[str, str] | None = None, body: bytes = b""
    ) -> None:
        self.status, self.headers, self.body = status, headers or {}, body
        self.requests: list[Request] = []
        self.port = 0
        self._server: asyncio.Server | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/hook"

    async def __aenter__(self) -> "Raw":
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc: object) -> None:
        assert self._server is not None
        self._server.close()
        await self._server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        raw = await reader.readuntil(b"\r\n\r\n")
        lines = raw.decode("latin-1").split("\r\n")[1:]
        head = {k.strip().lower(): v.strip() for k, _, v in (h.partition(":") for h in lines if h)}
        body = await reader.readexactly(int(head.get("content-length", "0")))
        self.requests.append(Request(head, body))
        extra = "".join(f"{k}: {v}\r\n" for k, v in self.headers.items())
        writer.write(
            f"HTTP/1.1 {self.status} X\r\n{extra}Content-Length: {len(self.body)}\r\n"
            f"Connection: close\r\n\r\n".encode()
            + self.body
        )
        await writer.drain()
        writer.close()


def closed_port_url() -> str:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"http://127.0.0.1:{port}/hook"


def now() -> datetime:
    return datetime.now(UTC)
