"""Utilidades de las pruebas de la API del grafo."""

import uuid
from typing import Any

import httpx

from tests.conftest import case_body


async def new_graph(client: httpx.AsyncClient) -> tuple[str, str]:
    """Crea un caso y devuelve (case_id, id de su «Grafo 1»)."""
    r = await client.post("/api/cases", json=case_body())
    assert r.status_code == 201, r.text
    case_id = r.json()["id"]
    graphs = (await client.get(f"/api/cases/{case_id}/graphs")).json()
    return case_id, graphs[0]["id"]


def op(type_: str, payload: dict[str, Any], op_id: str | None = None) -> dict[str, Any]:
    return {"op_id": op_id or str(uuid.uuid4()), "type": type_, "payload": payload}


def add(*values: str, type_id: str = "rastro.Domain", **extra: Any) -> dict[str, Any]:
    return op(
        "add_entities",
        {
            "entities": [
                {"tmp_id": f"t{i}-{v}", "type_id": type_id, "value": v, **extra}
                for i, v in enumerate(values)
            ]
        },
    )


async def post(
    client: httpx.AsyncClient, gid: str, base: int, *ops: dict[str, Any]
) -> httpx.Response:
    return await client.post(
        f"/api/graphs/{gid}/ops", json={"base_version": base, "ops": list(ops)}
    )


async def post_ok(
    client: httpx.AsyncClient, gid: str, base: int, *ops: dict[str, Any]
) -> dict[str, Any]:
    r = await post(client, gid, base, *ops)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def state(client: httpx.AsyncClient, gid: str) -> dict[str, Any]:
    r = await client.get(f"/api/graphs/{gid}/state")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def id_map(result: dict[str, Any]) -> dict[str, str]:
    return {f["tmp_id"]: f["id"] for f in result["effects"] if f["kind"] == "id_map"}
