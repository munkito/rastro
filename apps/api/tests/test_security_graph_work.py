"""Trabajo de CPU acotado en las operaciones del grafo (escaneo de F8, sin BD).

- F2: una fusión no salta el tope de 100 propiedades y 64 KiB.
- F4: `find_link` no ordena los enlaces del origen en cada elemento de `add_links`.
- F9: el `op_id` repetido se busca en tiempo lineal.
- F11: un enlace repetido sin propiedades no vuelve a medir las del existente.
- F15: `restore` no pide el historial de lo que ya existe y lo pide de una vez.
- F25: cambiar el peso no revalida las propiedades, y el trabajo de medir se cuenta en bytes.
"""

import time
import uuid
from typing import Any

import pytest

from rastro_api.core.graph import ops_entities, validate
from rastro_api.core.graph.ops import first_duplicate
from rastro_api.core.graph.prefetch import first_need
from rastro_api.core.graph.runner import IndexedOp
from rastro_api.core.graph.state import NeedMore
from rastro_api.core.graph.validate import Problem, WorkExceeded, WorkMeter, metering
from tests.graph_helpers import CAT, make_entity, make_link
from tests.test_graph_ops_pure import new, new_state, run


def _kind(st: Any, *ops: tuple[str, dict[str, Any]]) -> Problem:
    with pytest.raises(Problem) as err:
        run(st, *ops)
    return err.value


# --- F2 ---------------------------------------------------------------------------------------


def _loose(prefix: str, n: int) -> dict[str, Any]:
    return {f"{prefix}{i}": i for i in range(n)}


def test_merge_cannot_pass_the_property_count() -> None:
    old = make_entity("rastro.Domain", "a.com", properties=_loose("p", 99))  # + fqdn = 100
    item = new("t", "rastro.Domain", "a.com", properties={"q": 1})
    err = _kind(new_state([old]), ("add_entities", {"entities": [item]}))
    assert err.kind == "too_many_properties"
    assert err.loc == ("ops", 0, "payload", "entities", 0, "properties")


def test_merge_cannot_pass_the_property_bytes() -> None:
    old = make_entity("rastro.Domain", "a.com", properties={"a": "x" * 40_000})
    item = new("t", "rastro.Domain", "a.com", properties={"b": "y" * 40_000})
    assert _kind(new_state([old]), ("add_entities", {"entities": [item]})).kind == "too_large"


def test_merge_that_adds_nothing_still_merges() -> None:
    full = _loose("p", 99)
    old = make_entity("rastro.Domain", "a.com", properties=full)
    st = new_state([old])
    run(st, ("add_entities", {"entities": [new("t", "rastro.Domain", "a.com", properties={})]}))
    assert st.entities[old["id"]]["properties"] == old["properties"]


def test_absorb_cannot_pass_the_property_count() -> None:
    a = make_entity("rastro.Domain", "a.com", properties=_loose("p", 60))
    b = make_entity("rastro.Domain", "b.com", properties=_loose("q", 60))
    err = _kind(new_state([a, b]), ("update_entity", {"id": b["id"], "set": {"value": "a.com"}}))
    assert err.kind == "too_many_properties"


# --- F4 ---------------------------------------------------------------------------------------


def _link_batch_seconds(n: int, same_source: bool) -> float:
    hub, target = make_entity("rastro.Domain", "hub.com"), make_entity("rastro.Domain", "t.com")
    sources = (
        [hub] if same_source else [make_entity("rastro.Domain", f"s{i}.com") for i in range(n)]
    )
    items = [
        {
            "tmp_id": f"l{i}",
            "source_id": sources[0 if same_source else i]["id"],
            "target_id": target["id"],
            "label": str(i) if same_source else "",
        }
        for i in range(n)
    ]
    best = float("inf")
    for _ in range(3):
        st = new_state([*sources, target])
        start = time.perf_counter()
        run(st, ("add_links", {"links": items}))
        best = min(best, time.perf_counter() - start)
    return best


def test_links_from_one_source_cost_the_same_as_from_many() -> None:
    """Comparado con una referencia de la misma ejecución, no con un tiempo fijo."""
    n = 3000
    reference = _link_batch_seconds(n, same_source=False)
    hub = _link_batch_seconds(n, same_source=True)
    assert hub < 3 * reference, (hub, reference)


# --- F9 ---------------------------------------------------------------------------------------


class _Probe:
    calls = 0

    def __init__(self, n: int) -> None:
        self.n = n

    def __hash__(self) -> int:
        return hash(self.n)

    def __eq__(self, other: object) -> bool:
        _Probe.calls += 1
        return isinstance(other, _Probe) and other.n == self.n


def test_duplicate_op_id_search_is_linear() -> None:
    ids = [_Probe(i) for i in range(5000)] + [_Probe(4999)]
    _Probe.calls = 0
    assert first_duplicate(ids) == 5000
    assert _Probe.calls <= 10
    assert first_duplicate([uuid.uuid4() for _ in range(3)]) is None


# --- F11 --------------------------------------------------------------------------------------


def test_repeated_link_without_properties_does_not_measure_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = make_entity("rastro.Domain", "a.com"), make_entity("rastro.Domain", "b.com")
    lk = make_link(a, b, properties={"p": list(range(10_000))})
    st = new_state([a, b], [lk])
    calls: list[int] = []
    real = validate.json_bytes
    monkeypatch.setattr(validate, "json_bytes", lambda v: calls.append(1) or real(v))
    dup = [{"tmp_id": f"d{i}", "source_id": a["id"], "target_id": b["id"]} for i in range(50)]
    run(st, ("add_links", {"links": dup}))
    assert calls == []
    assert st.links[lk["id"]]["properties"] is lk["properties"]
    assert st.links[lk["id"]]["count"] == 51


# --- F15 --------------------------------------------------------------------------------------


def test_prefetch_does_not_load_history_up_front() -> None:
    a = make_entity("rastro.Domain", "a.com")
    need = first_need([IndexedOp(0, "restore", {"entities": [{"id": a["id"]}]})], CAT)
    assert need.records == set() and a["id"] in need.entities


def test_restore_of_an_existing_id_needs_no_history() -> None:
    a = make_entity("rastro.Domain", "a.com")
    st = new_state([a], complete=False)
    st.snap.missing_links.add(a["id"])  # nada más que cargar salvo el historial
    err = _kind(st, ("restore", {"entities": [{"id": a["id"]}]}))
    assert err.kind == "already_exists"


def test_restore_asks_all_missing_history_at_once() -> None:
    gone = [make_entity("rastro.Domain", f"{n}.com") for n in "abc"]
    st = new_state(complete=False)
    st.snap.missing_entities.update(e["id"] for e in gone)
    with pytest.raises(NeedMore) as need:
        run(st, ("restore", {"entities": [{"id": e["id"]} for e in gone]}))
    assert need.value.records == {e["id"] for e in gone}


# --- F25 --------------------------------------------------------------------------------------


def test_weight_change_does_not_revalidate_properties(monkeypatch: pytest.MonkeyPatch) -> None:
    a = make_entity("rastro.Domain", "a.com", properties={"p": list(range(10_000))})
    st = new_state([a])
    calls: list[int] = []
    real = ops_entities.check_properties
    monkeypatch.setattr(ops_entities, "check_properties", lambda *x: calls.append(1) or real(*x))
    ops = [("update_entity", {"id": a["id"], "set": {"weight": i % 2 + 1}}) for i in range(20)]
    run(st, *ops)
    assert calls == [] and st.entities[a["id"]]["weight"] == 2
    assert st.entities[a["id"]]["properties"] is a["properties"]


def test_measuring_is_charged_to_the_meter() -> None:
    a = make_entity("rastro.Domain", "a.com")
    big = {"p": "x" * 30_000}
    ops = [
        ("update_entity", {"id": a["id"], "set": {"properties": big, "weight": i}})
        for i in range(5)
    ]
    with metering(WorkMeter(100_000)), pytest.raises(WorkExceeded):
        run(new_state([a]), *ops)
    meter = WorkMeter(10_000_000)
    with metering(meter):
        run(new_state([a]), *ops)
    assert meter.used >= 5 * 30_000
