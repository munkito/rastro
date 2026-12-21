"""El cierre de una ejecución programada tiene un tope de trabajo (hallazgo de seguridad F12 del
21/12/2026): un diff cuyas marcas fallan todas no hace 2n-1 envíos de operaciones ni retiene el
barrido global de las machines."""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from rastro_api.core.graph.ops import InvalidOps
from rastro_api.core.machines import diff
from tests.conftest import MakeClient
from tests.f5adv_sched_support import entity_props, mk_sched
from tests.graph_api_helpers import post_ok, state
from tests.machine_run_fixtures import create_machine, graph_dns
from tests.schedule_fixtures import WATCH_MACHINE, Watch, watch
from tests.test_f5adv_sched_diff import Rig

__all__ = ["watch"]
N = 60  # entidades cuya marca no cabe (ya tienen el máximo de propiedades)


async def rig(w: Watch, ana: Any) -> Rig:
    """Como el de test_f5adv_sched_diff, con `limit: 256` (el de serie es 12)."""
    ref = await create_machine(ana, WATCH_MACHINE + "    limit: 256\n")
    gid, ids = await graph_dns(ana, "vigilado.ejemplo.com")
    return Rig(w, ana, gid, ids, await mk_sched(ana, gid, ref, ids[:1]))


def count_submits(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []
    real = diff.submit_ops

    async def counting(*a: Any, **k: Any) -> Any:
        calls.append(len(a[3]))
        return await real(*a, **k)

    monkeypatch.setattr(diff, "submit_ops", counting)
    return calls


async def fill_properties(client: Any, gid: str, values: set[str]) -> None:
    st = await state(client, gid)
    full = {f"p{i}": i for i in range(99)}  # con la del valor, 100
    ops = [
        {
            "op_id": str(uuid.uuid4()),
            "type": "update_entity",
            "payload": {"id": e["id"], "set": {"properties": full}},
        }
        for e in st["entities"]
        if e["value"] in values
    ]
    assert len(ops) == len(values)
    await post_ok(client, gid, st["version"], *ops)


async def test_unmarkable_entities_do_not_multiply_submits(
    watch: Watch, make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ana = await make_user("ana")
    r = await rig(watch, ana)
    first = [f"192.0.2.{i}" for i in range(1, N + 1)]
    await r.step(*first)  # línea base
    await fill_properties(ana, r.gid, set(first))
    calls = count_submits(monkeypatch)
    run = await r.step("198.51.100.7")  # las N desaparecen (no se pueden marcar) y 1 es nueva
    assert run.status == "done" and run.diff is not None
    assert run.diff["gone"] == N and run.diff["new"] == 1
    # Antes: un lote de N+1 que fallaba se partía hasta operaciones sueltas (2(N+1)-1 envíos).
    # Ahora las marcas que no caben se saltan antes de enviar.
    assert len(calls) <= 2
    assert run.diff["unmarked"] == N
    new = await entity_props(r.gid, "198.51.100.7")
    assert new is not None and new.get("watch_status") == "new"


async def test_a_close_whose_submits_always_fail_stops_at_the_budget(
    watch: Watch, make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ana = await make_user("ana")
    r = await rig(watch, ana)
    first = [f"192.0.2.{i}" for i in range(1, N + 1)]
    await r.step(*first)
    calls: list[int] = []

    async def failing(*a: Any, **k: Any) -> Any:
        calls.append(len(a[3]))
        raise InvalidOps([{"loc": ["ops"], "msg": "no", "type": "x"}])

    monkeypatch.setattr(diff, "submit_ops", failing)
    run = await r.step("198.51.100.7")
    assert run.status == "done" and run.diff is not None
    assert run.diff["gone"] == N and run.diff["new"] == 1
    assert len(calls) <= diff.MAX_SUBMITS_PER_CLOSE < 2 * (N + 1) - 1
    assert run.diff["unmarked"] == N + 1


async def test_one_tick_stops_closing_when_its_submit_budget_is_spent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rastro_worker import schedule_tick

    pending = [uuid.uuid4() for _ in range(10)]
    closed: list[uuid.UUID] = []

    async def fake_pending(now: Any) -> list[uuid.UUID]:
        return pending

    async def fake_close(ctx: Any, rid: uuid.UUID, now: Any) -> int:
        closed.append(rid)
        return diff.MAX_SUBMITS_PER_CLOSE  # cada cierre gasta su tope entero

    monkeypatch.setattr(schedule_tick, "pending_ids", fake_pending)
    monkeypatch.setattr(schedule_tick, "_close_one", fake_close)
    assert await schedule_tick.close_finished({}, datetime.now(UTC)) == len(closed)
    assert closed == pending[: schedule_tick.TICK_SUBMITS // diff.MAX_SUBMITS_PER_CLOSE]
    assert 0 < len(closed) < len(pending)
