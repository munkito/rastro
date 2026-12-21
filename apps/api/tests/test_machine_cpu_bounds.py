"""Cotas de CPU, memoria y tiempo del worker en machines (F5, F6, F7, F11 de la auditoría de
seguridad): presupuesto de evaluación compartido, cesión del bucle, páginas de operaciones
acotadas y plazo total de un webhook. Sin BD ni reloj: se miden trabajo hecho y límites."""

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from rastro_api.core.machines import expr_budget, steps_select, trigger_fire, trigger_scan, webhooks
from rastro_api.core.machines.expr_budget import BudgetExhausted, Meter
from rastro_sdk.machines import EntityView, ExprCostExceeded, parse
from rastro_sdk.machines.model import FilterStep

HEAVY = " or ".join(f'properties.p{i} == "x"' for i in range(30))  # decenas de nodos
CATALOG: Any = SimpleNamespace(is_ancestor=lambda a, b: False)


def views(n: int) -> list[tuple[uuid.UUID, EntityView]]:
    return [(uuid.uuid4(), EntityView("rastro.DNSName", f"h{i}", {}, None)) for i in range(n)]


def step(where: str) -> FilterStep:
    return FilterStep(where=where)


# ---------------------------------------------------------------------- F5


def test_meter_cuenta_el_coste_entre_entidades() -> None:
    meter = Meter(budget=500)
    expr = parse(HEAVY)
    view = EntityView("t", "v", {}, None)
    meter.evaluate(expr, view)
    first = meter.spent
    assert first > 0
    meter.evaluate(expr, view)
    assert meter.spent == 2 * first


def test_meter_agotado_lanza_budget_exhausted_y_es_expr_cost() -> None:
    meter = Meter(budget=100)
    expr, view = parse(HEAVY), EntityView("t", "v", {}, None)
    with pytest.raises(BudgetExhausted) as info:
        for _ in range(100):
            meter.evaluate(expr, view)
    assert isinstance(info.value, ExprCostExceeded)
    assert meter.spent <= 100


async def test_filter_con_muchas_entidades_falla_por_presupuesto_total() -> None:
    items = views(500)
    with pytest.raises(ExprCostExceeded):
        await steps_select.matching(CATALOG, items, step(HEAVY), budget=2_000)


async def test_filter_normal_no_cambia() -> None:
    items = views(50)
    got = await steps_select.matching(CATALOG, items, step('value startswith "h1"'))
    assert got == [i for i, v in items if v.value.startswith("h1")]


async def test_filter_cede_el_bucle_cada_tanda() -> None:
    ticks = 0
    stop = False

    async def ticker() -> None:
        nonlocal ticks
        while not stop:
            ticks += 1
            await asyncio.sleep(0)

    task = asyncio.create_task(ticker())
    await asyncio.sleep(0)
    before = ticks
    items = views(expr_budget.YIELD_EVERY * 4)
    await steps_select.matching(CATALOG, items, step('value startswith "h"'))
    stop = True
    await task
    assert ticks - before >= 4


# ---------------------------------------------------------------------- F6


class _Registry:
    def get(self, run: str) -> object:
        return object()

    def applies(self, spec: object, type_id: str) -> bool:
        return True


def _found(n: int) -> list[trigger_scan.NewEntity]:
    return [trigger_scan.NewEntity(uuid.uuid4(), None, i) for i in range(n)]


async def _choose(
    monkeypatch: pytest.MonkeyPatch, found: list[trigger_scan.NewEntity], when: str, **kw: Any
) -> tuple[dict[tuple[int, int], list[uuid.UUID]], int | None]:
    async def origins(db: object, ids: object) -> dict[Any, Any]:
        return {}

    async def entity_views(db: object, gid: object, ids: list[uuid.UUID]) -> dict[Any, Any]:
        return {i: EntityView("rastro.DNSName", "h", {}, None) for i in ids}

    async def view_sizes(db: object, gid: object, ids: list[uuid.UUID]) -> dict[Any, int]:
        return {i: 1 for i in ids}

    monkeypatch.setattr(trigger_scan, "origins", origins)
    monkeypatch.setattr(trigger_scan, "view_sizes", view_sizes)
    monkeypatch.setattr(trigger_scan, "entity_views", entity_views)
    defn: Any = SimpleNamespace(triggers=[SimpleNamespace(run="x", when=when)])
    t: Any = SimpleNamespace(
        row=SimpleNamespace(machine_ref="m"), graph=SimpleNamespace(id=uuid.uuid4())
    )
    deps: Any = SimpleNamespace(registry=_Registry())
    return await trigger_fire._choose(None, deps, t, defn, found, **kw)  # type: ignore[arg-type]


async def test_barrido_normal_elige_todo(monkeypatch: pytest.MonkeyPatch) -> None:
    found = _found(30)
    groups, resume = await _choose(monkeypatch, found, 'value == "h"')
    assert resume is None and [len(v) for v in groups.values()] == [30]


async def test_barrido_agotado_no_pierde_entidades(monkeypatch: pytest.MonkeyPatch) -> None:
    # 40 operaciones de 10 entidades; el presupuesto no da para todas en un barrido
    found = [trigger_scan.NewEntity(uuid.uuid4(), None, 1 + i // 10) for i in range(400)]
    chosen: list[uuid.UUID] = []
    pending = found
    sweeps = 0
    while pending:
        groups, resume = await _choose(monkeypatch, pending, 'value == "h"', budget=300)
        sweeps += 1
        got = [e for ids in groups.values() for e in ids]
        chosen += got
        if resume is None:
            break
        pending = [n for n in pending if n.seq >= resume]  # el cursor queda en resume - 1
        assert (len(got) < 400 and len(pending) < len(found)) or sweeps > 1
        assert sweeps < 100
    assert sweeps > 1  # de verdad se partió
    assert sorted(chosen) == sorted(n.entity_id for n in found)  # ni una pérdida ni duplicados


async def test_una_operacion_sola_mayor_que_el_presupuesto_se_evalua_entera(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = [trigger_scan.NewEntity(uuid.uuid4(), None, 7) for _ in range(200)]
    groups, resume = await _choose(monkeypatch, found, 'value == "h"', budget=50)
    assert resume is None and sum(len(v) for v in groups.values()) == 200


# ---------------------------------------------------------------------- F7


class _Rows:
    def __init__(self, rows: list[Any]) -> None:
        self.rows = rows

    def all(self) -> list[Any]:
        return self.rows


class _FakeDb:
    """Operaciones `add_entities` infinitas de 5.000 elementos; apunta cada página pedida. La
    página trae solo `seq`; la extracción (`_NEW_SQL`) devuelve `(seq, id, run_id)`."""

    def __init__(self) -> None:
        self.limits: list[int] = []
        self.seq = 0

    async def execute(self, stmt: Any, params: Any = None) -> _Rows:
        if params is not None:  # extracción de una página: solo ids, nunca documentos
            return _Rows(
                [(s, str(uuid.uuid4()), None) for s in params["seqs"] for _ in range(5000)]
            )
        limit = int(stmt._limit_clause.value)
        self.limits.append(limit)
        rows = []
        for _ in range(limit):
            self.seq += 1
            rows.append((self.seq,))
        return _Rows(rows)


async def test_lectura_de_operaciones_acotada_en_memoria_y_en_trabajo() -> None:
    db = _FakeDb()
    found, cursor = await trigger_scan.read_new(db, uuid.uuid4(), 0, 10**9)  # type: ignore[arg-type]
    assert max(db.limits) * 5000 <= trigger_scan.MAX_ITEMS_PER_PAGE
    assert len(found) < trigger_scan.MAX_FOUND + trigger_scan.MAX_ITEMS_PER_PAGE
    assert len(found) >= trigger_scan.MAX_FOUND
    assert cursor == db.seq < 10**9  # el cursor solo llega hasta lo leído


async def test_lectura_pequena_llega_hasta_el_final() -> None:
    class Small(_FakeDb):
        async def execute(self, stmt: Any, params: Any = None) -> _Rows:
            return _Rows([])

    found, cursor = await trigger_scan.read_new(Small(), uuid.uuid4(), 5, 77)  # type: ignore[arg-type]
    assert found == [] and cursor == 77


# --------------------------------------------------------------------- F11


class _Hang:
    async def post(self, url: str, **kw: Any) -> Any:
        await asyncio.sleep(3600)

    async def aclose(self) -> None:
        return None


async def test_webhook_tiene_plazo_total(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(webhooks, "DEADLINE", 0.05)
    res = await webhooks.post(
        "https://secret-host.example/hook?token=abc", "s", "e", b"{}",
        allow=[], timestamp=1, client=_Hang(),  # type: ignore[arg-type]
    )  # fmt: skip
    assert not res.ok and res.status is None
    assert res.error == "tiempo agotado"
    assert "secret-host" not in (res.error or "") and "token" not in (res.error or "")


def test_plazo_total_mayor_que_el_de_lectura_y_menor_que_el_del_job() -> None:
    assert webhooks.TIMEOUT < webhooks.DEADLINE <= 30


async def test_el_tope_del_barrido_se_mantiene_tras_la_primera_operacion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # F8: la primera operación se evalúa entera aunque pase del tope, pero las siguientes no
    # heredan un presupuesto ilimitado: se aplazan al barrido siguiente
    found = [trigger_scan.NewEntity(uuid.uuid4(), None, 1) for _ in range(200)]
    found += [trigger_scan.NewEntity(uuid.uuid4(), None, 2) for _ in range(200)]
    groups, resume = await _choose(monkeypatch, found, 'value == "h"', budget=50)
    assert resume == 2
    assert sum(len(v) for v in groups.values()) == 200
