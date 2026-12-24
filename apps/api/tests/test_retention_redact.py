"""Purga (F8-03): el registro de operaciones no guarda los valores personales purgados.

El registro (`graph_ops`) es append-only, pero sus `add`, `update`, `restore` y la copia que guarda
cada `delete` llevan el valor, las propiedades, la nota y los ajustes de presentación. La purga los
tacha (`[redacted]`) con la única vía que deja el trigger: registrar los ids en
`graph_ops_redactions`; el trigger rehace la fila desde la anterior y no acepta otro contenido.
Lo tachado no se puede restaurar. Un tipo que ya no está en el catálogo cuenta como personal.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph.validate import Problem
from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import Entity, GraphOp
from rastro_api.db.models import Case
from rastro_api.main import app
from rastro_worker import retention_tick
from tests.conftest import MakeClient
from tests.graph_api_helpers import add, op, post, post_ok, state
from tests.graph_helpers import make_entity
from tests.retention_support import TODAY, days, make_case, populate, set_retention
from tests.test_graph_ops_pure import new_state, run

SECRETS = ("Ana Prueba", "ana@ejemplo.com", "Nota de Ana", "Bea Borrada", "ana-alias", "Gone Val")


def _ctx() -> dict[str, Any]:
    return {"catalog": app.state.catalog}


async def _log_text(gid: str) -> str:
    async with AsyncSession(get_engine()) as db:
        rows = (
            await db.execute(
                select(GraphOp.payload, GraphOp.effects).where(GraphOp.graph_id == uuid.UUID(gid))
            )
        ).all()
    return repr([(p, e) for p, e in rows])


async def _version(client: Any, gid: str) -> int:
    return int((await state(client, gid))["version"])


async def _history(client: Any, gid: str, ids: dict[str, str]) -> str:
    """Nota y propiedades sobre la persona, un enlace con etiqueta y una persona ya borrada."""
    v = await _version(client, gid)
    upd = op(
        "update_entity",
        {"id": ids["person"], "set": {"note": "Nota de Ana", "properties": {"alias": "ana-alias"}}},
    )
    res = await post_ok(client, gid, v, upd)
    res = await post_ok(client, gid, res["version"], add("Bea Borrada", type_id="rastro.Person"))
    bea = next(f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map")
    await post_ok(client, gid, res["version"], op("delete", {"entity_ids": [bea]}))
    return bea


async def _unknown_type_entity(gid: str) -> str:
    """Una entidad de un paquete desinstalado: su tipo ya no está en el catálogo."""
    eid, now = uuid.uuid4(), datetime.now(UTC)
    async with AsyncSession(get_engine()) as db:
        row = Entity(
            id=eid, graph_id=uuid.UUID(gid), type_id="pkg.GoneType", value="Gone Val",
            value_norm="gone val", properties={}, display_overrides={}, weight=0, note="",
            overlays=[], pinned=False, x=0.0, y=0.0, created_by="ana", created_at=now,
            updated_at=now, provenance=[],
        )  # fmt: skip
        db.add(row)
        await db.commit()
    return str(eid)


async def test_op_log_holds_no_personal_values(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    case_id, gid = await make_case(ana, "vencido")
    ids = await populate(ana, gid)
    await _history(ana, gid, ids)
    gone = await _unknown_type_entity(gid)
    before = await _log_text(gid)
    assert all(s in before for s in SECRETS[:5])
    await set_retention(case_id, TODAY - days(8))

    assert (await retention_tick.run(_ctx(), today=TODAY))["purged"] == 1

    after = await _log_text(gid)
    for secret in SECRETS:
        assert secret not in after, secret
    assert "[redacted]" in after
    assert "otro.com" in after  # lo no personal sigue
    async with AsyncSession(get_engine()) as db:
        assert await db.get(Entity, uuid.UUID(gone)) is None  # tipo desconocido: personal
        n = await db.scalar(
            text("SELECT count(*) FROM graph_ops_redactions WHERE graph_id = :g"),
            {"g": uuid.UUID(gid)},
        )
    assert n and n >= 4  # persona, correo, la borrada, la desconocida y sus enlaces


async def test_purged_entity_cannot_be_restored(make_user: MakeClient) -> None:
    """Aunque alguien quitara la marca de purgado, el registro ya no tiene qué restaurar."""
    ana = await make_user("ana")
    case_id, gid = await make_case(ana, "vencido")
    ids = await populate(ana, gid)
    await set_retention(case_id, TODAY - days(8))
    await retention_tick.run(_ctx(), today=TODAY)
    async with AsyncSession(get_engine()) as db:
        await db.execute(update(Case).where(Case.id == uuid.UUID(case_id)).values(purged_at=None))
        await db.commit()
    v = await _version(ana, gid)
    person = {"id": ids["person"], "type_id": "rastro.Person", "value": "[redacted]"}
    link = {"id": ids["l_person_email"], "source_id": ids["person"], "target_id": ids["email"]}
    r = await post(ana, gid, v, op("restore", {"entities": [person]}))
    assert r.status_code == 422, r.text
    assert r.json()["detail"][0]["type"] == "purged"
    r = await post(ana, gid, v, op("restore", {"links": [link]}))
    assert r.status_code == 422, r.text
    assert r.json()["detail"][0]["type"] == "purged"


def test_restore_refuses_redacted_state() -> None:
    a = make_entity("rastro.Person", "[redacted]")
    st = new_state(records={("entity", a["id"]): [{**a, "redacted": True}]})
    with pytest.raises(Problem) as err:
        run(st, ("restore", {"entities": [{"id": a["id"]}]}))
    assert err.value.kind == "purged"


async def test_trigger_still_blocks_plain_updates(make_user: MakeClient) -> None:
    ana = await make_user("ana")
    _, gid = await make_case(ana)
    await post_ok(ana, gid, 0, add("a.com"))
    for sql in (
        "UPDATE graph_ops SET payload = '{}'::jsonb WHERE graph_id = :g",
        "DELETE FROM graph_ops WHERE graph_id = :g",
    ):
        async with AsyncSession(get_engine()) as db:
            with pytest.raises(DBAPIError, match="append-only"):
                await db.execute(text(sql), {"g": uuid.UUID(gid)})
            await db.rollback()


async def test_trigger_only_allows_the_redaction(make_user: MakeClient) -> None:
    """Con ids registrados, un UPDATE no escribe lo que trae: la fila queda tachada y nada más."""
    ana = await make_user("ana")
    case_id, gid = await make_case(ana, "vencido")
    await populate(ana, gid)
    await set_retention(case_id, TODAY - days(8))
    await retention_tick.run(_ctx(), today=TODAY)
    g = uuid.UUID(gid)
    async with AsyncSession(get_engine()) as db:
        first = await db.scalar(
            select(GraphOp).where(GraphOp.graph_id == g).order_by(GraphOp.seq).limit(1)
        )
        assert first is not None
        old_payload, old_effects = first.payload, first.effects
        await db.execute(
            text(
                "UPDATE graph_ops SET payload = '{\"forged\": 1}'::jsonb, "
                "effects = '[]'::jsonb WHERE graph_id = :g AND seq = 1"
            ),
            {"g": g},
        )
        await db.commit()
        row = (
            await db.execute(
                select(GraphOp.payload, GraphOp.effects).where(
                    GraphOp.graph_id == g, GraphOp.seq == 1
                )
            )
        ).one()
    assert (row.payload, row.effects) == (old_payload, old_effects)
    async with AsyncSession(get_engine()) as db:
        with pytest.raises(DBAPIError, match="append-only"):
            await db.execute(
                text("UPDATE graph_ops SET author = 'x' WHERE graph_id = :g"), {"g": g}
            )
        await db.rollback()
