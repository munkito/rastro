"""Ayudas de las pruebas adversariales de triggers (F5 · E5): contexto del worker, altas por API,
barridos hasta que se estabiliza, lectura de avisos y de la fila de ajustes."""

import asyncio
from typing import Any

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.main import app
from tests.conftest import Client
from tests.graph_api_helpers import add, id_map, op, post_ok
from tests.machine_run_fixtures import drain, tick, wctx
from tests.trigger_fixtures import trigger_runs

pytest_plugins = ["tests.trigger_fixtures"]


def ctx_for(reg: TransformRegistry) -> dict[str, Any]:
    return {**wctx(reg), "machines": app.state.machines}


async def version(client: Client, gid: str) -> int:
    v: int = (await client.get(f"/api/graphs/{gid}/state")).json()["version"]
    return v


async def add_dns(client: Client, gid: str, *values: str, type_id: str = "rastro.DNSName") -> Any:
    """Alta de entidades (una operación `add_entities`). Devuelve `{tmp_id: id}`."""
    res = await post_ok(client, gid, await version(client, gid), add(*values, type_id=type_id))
    return id_map(res["results"][0])


async def delete_ids(client: Client, gid: str, ids: list[str]) -> Any:
    res = await post_ok(
        client, gid, await version(client, gid), op("delete", {"entity_ids": ids, "link_ids": []})
    )
    return res["results"][0]["effects"]


async def settle(ctx: dict[str, Any], rounds: int = 8) -> None:
    """Barre y ejecuta lo encolado varias veces (el bucle A → B → A necesita varias vueltas)."""
    for _ in range(rounds):
        await tick(ctx)
        await drain(ctx)


async def fired(gid: str) -> int:
    """Entradas totales lanzadas por triggers en el grafo."""
    return sum(r.total for r in await trigger_runs(gid))


async def concurrent_sweeps(ctx: dict[str, Any], n: int) -> None:
    from rastro_worker import triggers_tick

    await asyncio.gather(*(triggers_tick.run(ctx) for _ in range(n)))


async def graph_keys(gid: str) -> list[Any]:
    return list(await app.state.arq.keys(f"*{gid}*"))


async def user_id(admin: Client, username: str) -> str:
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    return str(users[username])


async def inbox(client: Client, kind: str) -> list[dict[str, Any]]:
    r = await client.get("/api/notifications", params={"limit": 100})
    assert r.status_code == 200, r.text
    return [n for n in r.json()["items"] if n["kind"] == kind]


async def sweeps(ctx: dict[str, Any], rounds: int = 3) -> None:
    """Solo barridos (sin ejecutar lo encolado): para ráfagas grandes."""
    for _ in range(rounds):
        await tick(ctx)
