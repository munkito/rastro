"""Apoyo de las pruebas adversariales de F5 (ejecuciones y definiciones de machines).

Solo usa el contrato público (docs/api/F5.md) y las fixtures de las pruebas."""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from rastro_api.main import app
from tests.conftest import Client
from tests.graph_api_helpers import add, post_ok

pytest_plugins = ["tests.machine_run_fixtures"]

HEAD = "display_name: Adv\ninput: rastro.DNSName\nsteps:\n"
ONE = HEAD + "  - run: demo.x.dns_to_ip\n"
DOMAIN = "display_name: Adv\ninput: rastro.Domain\nsteps:\n"
PUBLIC_ORIGIN = os.environ.get("RASTRO_PUBLIC_URL", "https://localhost")


def yml(*steps: str, head: str = HEAD, extra: str = "") -> str:
    """Una machine con los pasos dados (cada uno, el texto de un elemento de la lista)."""
    pre, _, _ = head.rpartition("steps:\n")
    return pre + extra + "steps:\n" + "".join(f"  - {s}\n" for s in steps)


async def mk(client: Client, yaml: str) -> Any:
    return await client.post("/api/machines", json={"yaml": yaml})


async def validate(client: Client, yaml: str) -> dict[str, Any]:
    r = await client.post("/api/machines/validate", json={"yaml": yaml})
    assert r.status_code == 200, r.text[:300]
    body: dict[str, Any] = r.json()
    return body


def codes(body: dict[str, Any]) -> set[str]:
    return {p["code"] for p in body["problems"]}


async def entity_ids(
    client: Client, gid: str, version: int, type_id: str, *values: str
) -> list[str]:
    res = await post_ok(client, gid, version, add(*values, type_id=type_id))
    return [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]


def cookie_header(client: Client) -> str:
    return "; ".join(f"{c.name}={c.value}" for c in client.cookies.jar)


@asynccontextmanager
async def serving() -> AsyncIterator[int]:
    """La app en un puerto local, dentro del mismo bucle de eventos que las pruebas."""
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, lifespan="off", log_level="error")
    )
    task = asyncio.create_task(server.serve())
    for _ in range(500):
        if server.started:
            break
        await asyncio.sleep(0.01)
    assert server.started
    port: int = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield port
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 10)


async def ws_probe(
    port: int, run_id: str, cookie: str | None, origin: str | None = PUBLIC_ORIGIN
) -> tuple[str, Any]:
    """('close', código) | ('http', estado) | ('msg', primer mensaje JSON)."""
    import json

    headers: dict[str, str] = {}
    if cookie:
        headers["Cookie"] = cookie
    if origin is not None:
        headers["Origin"] = origin
    try:
        async with connect(
            f"ws://127.0.0.1:{port}/api/ws/machine-runs/{run_id}",
            additional_headers=headers,
            origin=None,
            open_timeout=10,
        ) as ws:
            try:
                msg = await asyncio.wait_for(ws.recv(), 10)
            except ConnectionClosed as e:
                return "close", e.rcvd.code if e.rcvd else None
            return "msg", json.loads(msg)
    except InvalidStatus as e:
        return "http", e.response.status_code
    except ConnectionClosed as e:
        return "close", e.rcvd.code if e.rcvd else None


def rand_ref() -> str:
    return f"custom.{uuid.uuid4()}"
