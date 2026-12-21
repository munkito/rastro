"""Memoria del worker en machines y triggers (auditoría 21/12, F2 y F4): los pasos que no miran
propiedades no las leen; los que sí, las leen por tandas acotadas en bytes y con un tope total
por paso (`props_too_large`); el barrido de triggers no trae a Python las operaciones enteras
y lee las vistas por tandas, cortando entre operaciones al pasar del tope de bytes."""

import re
import uuid
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines import trigger_fire, trigger_scan, view_batches
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import GraphOp
from rastro_sdk.machines import EntityView
from tests.conftest import Client
from tests.graph_api_helpers import new_graph, op, post_ok
from tests.machine_run_fixtures import create_machine, drain, get_run, launch, wctx

pytest_plugins = ["tests.machine_run_fixtures"]

U = [uuid.UUID(int=i) for i in range(1, 20)]


def machine(*steps: str) -> str:
    body = "".join(f"  - {s}\n" for s in steps)
    return f"display_name: Memoria\ninput: rastro.DNSName\nsteps:\n{body}"


async def graph_with_props(client: Client, props: list[dict[str, Any]]) -> tuple[str, list[str]]:
    _, gid = await new_graph(client)
    items = [
        {"tmp_id": f"t{i}", "type_id": "rastro.DNSName", "value": f"h{i}.example",
         "properties": p}
        for i, p in enumerate(props)
    ]  # fmt: skip
    res = await post_ok(client, gid, 0, op("add_entities", {"entities": items}))
    return gid, [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]


async def run_machine(admin: Client, reg: TransformRegistry, yaml: str, n: int) -> dict[str, Any]:
    gid, ids = await graph_with_props(admin, [{"n": str(i % 2)} for i in range(n)])
    r = await launch(admin, gid, await create_machine(admin, yaml), ids)
    assert r.status_code == 202, r.text
    await drain(wctx(reg))
    return await get_run(admin, r.json()["id"])


@pytest.fixture
def sql() -> Iterator[list[str]]:
    seen: list[str] = []

    def spy(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        seen.append(statement)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", spy)
    yield seen
    event.remove(engine, "before_cursor_execute", spy)


PROPS_COLUMN = re.compile(r"(?<!CAST\()entities\.properties")


# ---------------------------------------------------------------------- F2


def test_plan_parte_por_bytes_y_por_filas() -> None:
    items = [(U[i], 40) for i in range(10)]
    by_bytes = view_batches.plan(items, batch_bytes=100, batch_rows=50)
    assert [len(b) for b in by_bytes] == [2, 2, 2, 2, 2]
    by_rows = view_batches.plan(items, batch_bytes=10**9, batch_rows=3)
    assert [len(b) for b in by_rows] == [3, 3, 3, 1]
    assert [e for b in by_rows for e in b] == [e for e, _ in items]  # mismo orden, sin pérdidas
    huge = view_batches.plan([(U[0], 500), (U[1], 1)], batch_bytes=100, batch_rows=50)
    assert huge == [[U[0]], [U[1]]]  # una entidad mayor que la tanda va sola


async def test_pasos_sin_expresion_no_leen_propiedades(
    admin: Client, reg: TransformRegistry, sql: list[str]
) -> None:
    yaml = machine(
        "filter: {type: rastro.DNSName}", "bookmark: red", "select: {bookmark: red}",
        "run: demo.x.dns_to_ip",
    )  # fmt: skip
    got = await run_machine(admin, reg, yaml, 4)
    assert got["status"] == "done", got
    scoped = [s for s in sql if "machine_run_entities" in s]
    assert scoped and not [s for s in scoped if PROPS_COLUMN.search(s)]


async def test_filtro_con_expresion_lee_por_tandas(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(view_batches, "BATCH_ROWS", 2)
    calls: list[int] = []
    real = view_batches.load

    async def spy(db: AsyncSession, gid: uuid.UUID, ids: list[uuid.UUID]) -> Any:
        calls.append(len(ids))
        return await real(db, gid, ids)

    monkeypatch.setattr(view_batches, "load", spy)
    got = await run_machine(admin, reg, machine("filter: {where: \"properties.n == '1'\"}"), 5)
    assert got["status"] == "done", got
    [step] = got["steps"]
    assert step["inputs"] == 5 and step["outputs"] == 2  # n = 1 en h1 y h3
    assert calls and max(calls) <= 2 and sum(calls) == 5


async def test_filtro_que_pasa_del_tope_de_bytes_falla_limpio(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(view_batches, "STEP_MAX_BYTES", 10)
    loaded: list[int] = []

    async def spy(db: AsyncSession, gid: uuid.UUID, ids: list[uuid.UUID]) -> Any:
        loaded.append(len(ids))
        return {}

    monkeypatch.setattr(view_batches, "load", spy)
    got = await run_machine(admin, reg, machine("filter: {where: \"properties.n == '1'\"}"), 3)
    assert got["status"] == "error" and got["error"]["code"] == "props_too_large", got
    assert loaded == []  # falla antes de leer ninguna propiedad


# ---------------------------------------------------------------------- F4


async def test_lectura_de_operaciones_no_trae_documentos_y_coincide(admin: Client) -> None:
    gid, ids = await graph_with_props(admin, [{"pad": "x" * 2000} for _ in range(3)])
    run_id = uuid.uuid4()
    async with AsyncSession(get_engine()) as db:  # copia con `_provenance` (como las del worker)
        row = await db.scalar(select(GraphOp).where(GraphOp.graph_id == uuid.UUID(gid)))
        assert row is not None
        payload = {"entities": [dict(e) for e in row.payload["entities"]]}
        payload["entities"][1]["_provenance"] = [{"run_id": str(run_id)}]
        effects = [*row.effects, {"kind": "id_map", "tmp_id": "t2", "id": str(U[0]),
                                  "merged": True}]  # fmt: skip
        db.add(GraphOp(graph_id=row.graph_id, seq=row.seq + 1, op_id=uuid.uuid4(),
                       type="add_entities", payload=payload, effects=effects, author="x",
                       author_kind="user"))  # fmt: skip
        expected = trigger_scan.created_entities(row.seq, row.payload, row.effects)
        expected += trigger_scan.created_entities(row.seq + 1, payload, effects)
        await db.commit()

    seen: list[Any] = []

    class Spy:
        def __init__(self, db: AsyncSession) -> None:
            self.db = db

        async def execute(self, *args: Any, **kw: Any) -> Any:
            res = await self.db.execute(*args, **kw)
            rows = res.all()
            seen.extend(v for r in rows for v in r)
            return SimpleNamespace(all=lambda: rows)

    async with AsyncSession(get_engine()) as db:
        found, cursor = await trigger_scan.read_new(Spy(db), uuid.UUID(gid), 0, 10**6)  # type: ignore[arg-type]
    assert found == expected and [str(n.entity_id) for n in found] == ids + ids
    assert [n.run_id for n in found] == [None, None, None, None, run_id, None]
    assert cursor == 10**6
    assert not [v for v in seen if isinstance(v, dict | list)]  # ni payload ni effects enteros


class _Registry:
    def get(self, run: str) -> object:
        return object()

    def applies(self, spec: object, type_id: str) -> bool:
        return True


async def _choose(
    monkeypatch: pytest.MonkeyPatch, found: list[trigger_scan.NewEntity], calls: list[int],
    **kw: Any,
) -> tuple[dict[tuple[int, int], list[uuid.UUID]], int | None]:  # fmt: skip
    async def origins(db: object, ids: object) -> dict[Any, Any]:
        return {}

    async def view_sizes(db: object, gid: object, ids: list[uuid.UUID]) -> dict[Any, int]:
        return {i: 100 for i in ids}

    async def entity_views(db: object, gid: object, ids: list[uuid.UUID]) -> dict[Any, Any]:
        calls.append(len(ids))
        return {i: EntityView("rastro.DNSName", "h", {}, None) for i in ids}

    monkeypatch.setattr(trigger_scan, "origins", origins)
    monkeypatch.setattr(trigger_scan, "view_sizes", view_sizes)
    monkeypatch.setattr(trigger_scan, "entity_views", entity_views)
    defn: Any = SimpleNamespace(triggers=[SimpleNamespace(run="x", when='value == "h"')])
    t: Any = SimpleNamespace(
        row=SimpleNamespace(machine_ref="m"), graph=SimpleNamespace(id=uuid.uuid4())
    )
    deps: Any = SimpleNamespace(registry=_Registry())
    return await trigger_fire._choose(None, deps, t, defn, found, **kw)  # type: ignore[arg-type]


async def test_barrido_lee_vistas_por_tandas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(view_batches, "BATCH_ROWS", 3)
    calls: list[int] = []
    found = [trigger_scan.NewEntity(uuid.uuid4(), None, 1 + i // 4) for i in range(20)]
    groups, resume = await _choose(monkeypatch, found, calls)
    assert resume is None and sum(len(v) for v in groups.values()) == 20
    assert max(calls) <= 3 and sum(calls) == 20


async def test_barrido_corta_por_bytes_sin_perder_nada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(view_batches, "BATCH_ROWS", 5)
    found = [trigger_scan.NewEntity(uuid.uuid4(), None, 1 + i // 10) for i in range(100)]
    chosen: list[uuid.UUID] = []
    pending, sweeps = found, 0
    while pending:
        calls: list[int] = []
        groups, resume = await _choose(monkeypatch, pending, calls, max_bytes=2_500)
        sweeps += 1
        assert sum(calls) * 100 <= 2_500 + 10 * 100  # el tope, más como mucho la primera op
        chosen += [e for ids in groups.values() for e in ids]
        if resume is None:
            break
        pending = [n for n in pending if n.seq >= resume]
        assert sweeps < 50
    assert sweeps > 1
    assert sorted(chosen) == sorted(n.entity_id for n in found)


async def test_una_operacion_mayor_que_el_tope_de_bytes_se_lee_entera(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(view_batches, "BATCH_ROWS", 5)
    found = [trigger_scan.NewEntity(uuid.uuid4(), None, 3) for _ in range(40)]
    calls: list[int] = []
    groups, resume = await _choose(monkeypatch, found, calls, max_bytes=500)
    assert resume is None and sum(len(v) for v in groups.values()) == 40
    assert max(calls) <= 5
