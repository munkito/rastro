"""Un `op_id` ya aplicado solo se reenvía con la misma clase de autor (pista del escaneo de F8).

Las machines y los transforms derivan sus `op_id` del id de la ejecución o del job (uuid5), que
ve cualquier editor del caso. Si un usuario planta antes una operación con ese `op_id`, la
idempotencia devolvía su resultado a la machine o al transform como si fuera el suyo: la marca o
el paso no se hacía y no quedaba error, o el transform adoptaba entidades ajenas como resultado.
Ahora se rechaza con 422 `op_id_taken`.
"""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph.ops import InvalidOps, OpIn, submit_ops
from rastro_api.db.base import get_engine
from rastro_api.main import app
from tests.conftest import Client
from tests.graph_api_helpers import add, new_graph, post_ok, state


async def _submit(gid: str, version: int, op: OpIn, kind: str) -> object:
    async with AsyncSession(get_engine()) as db:
        out = await submit_ops(
            db, uuid.UUID(gid), version, [op], catalog=app.state.catalog,
            author=f"{kind}:x", author_kind=kind,
        )  # fmt: skip
        await db.commit()
        return out


async def test_machine_cannot_adopt_a_user_op(admin: Client) -> None:
    _, gid = await new_graph(admin)
    planted = uuid.uuid4()  # el que la machine calcularía con uuid5
    body = add("plantado.com")
    body["op_id"] = str(planted)
    await post_ok(admin, gid, 0, body)
    op = OpIn(planted, "add_entities", add("de-la-machine.com")["payload"])
    with pytest.raises(InvalidOps) as err:
        await _submit(gid, 1, op, "machine")
    assert err.value.errors[0]["type"] == "op_id_taken"
    assert err.value.errors[0]["loc"] == ["ops", 0, "op_id"]
    values = {e["value"] for e in (await state(admin, gid))["entities"]}
    assert values == {"plantado.com"}


async def test_user_cannot_replay_a_transform_op(admin: Client) -> None:
    _, gid = await new_graph(admin)
    oid = uuid.uuid4()
    await _submit(gid, 0, OpIn(oid, "add_entities", add("resultado.com")["payload"]), "transform")
    body = add("otro.com")
    body["op_id"] = str(oid)
    r = await admin.post(f"/api/graphs/{gid}/ops", json={"base_version": 1, "ops": [body]})
    assert r.status_code == 422, r.text
    assert r.json()["detail"][0]["type"] == "op_id_taken"


async def test_same_kind_retry_is_still_idempotent(admin: Client) -> None:
    _, gid = await new_graph(admin)
    oid = uuid.uuid4()
    op = OpIn(oid, "add_entities", add("una-vez.com")["payload"])
    first = await _submit(gid, 0, op, "machine")
    again = await _submit(gid, 1, op, "machine")
    assert getattr(again, "applied") == 0  # noqa: B009
    assert getattr(again, "results") == getattr(first, "results")  # noqa: B009
    assert len((await state(admin, gid))["entities"]) == 1
