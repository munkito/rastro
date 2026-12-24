"""Pistas del escaneo de F8 sin seguimiento, en el núcleo del grafo (sin BD).

- Una procedencia repetida no se copia en cada alta duplicada (`union_by_id`).
- Muchas entidades con el mismo `value_norm` que no se pueden fundir (ficheros con el mismo
  nombre y distinto sha256): recorrer las candidatas cuenta en el presupuesto de trabajo.
- Un agente (`append_only`) no esconde un tipo personal dentro de uno que no lo es.
"""

import time
from typing import Any

import pytest

from rastro_api.core.graph.merge import pick_target, union_by_id
from rastro_api.core.graph.state import GraphState
from rastro_api.core.graph.validate import CANDIDATE_WORK, WorkExceeded, WorkMeter, metering
from tests.graph_helpers import CAT, make_entity, make_link, prov
from tests.test_graph_ops_pure import id_maps, new, new_state, run

# --- procedencia ------------------------------------------------------------------------------


def test_union_with_nothing_new_is_the_same_list() -> None:
    a = [prov(i) for i in range(1000)]
    assert union_by_id(a, []) is a
    assert union_by_id(a, [prov(1)]) == a  # ya estaba: mismo contenido
    assert union_by_id(a, [prov(5000)])[-1] == prov(5000)


def test_repeated_link_keeps_the_provenance_object() -> None:
    a, b = make_entity("rastro.Domain", "a.com"), make_entity("rastro.Domain", "b.com")
    lk = make_link(a, b, provenance=[prov(i) for i in range(1000)])
    st = new_state([a, b], [lk])
    dup = [{"tmp_id": f"d{i}", "source_id": a["id"], "target_id": b["id"]} for i in range(20)]
    run(st, ("add_links", {"links": dup}))
    assert st.links[lk["id"]]["provenance"] is lk["provenance"]
    assert st.links[lk["id"]]["count"] == 21


def _dup_links_seconds(n_prov: int, n: int = 5000) -> float:
    a, b = make_entity("rastro.Domain", "a.com"), make_entity("rastro.Domain", "b.com")
    lk = make_link(a, b, provenance=[prov(i) for i in range(n_prov)])
    dup = [{"tmp_id": f"d{i}", "source_id": a["id"], "target_id": b["id"]} for i in range(n)]
    best = float("inf")
    for _ in range(3):
        st = new_state([a, b], [lk])
        start = time.perf_counter()
        run(st, ("add_links", {"links": dup}))
        best = min(best, time.perf_counter() - start)
    return best


def test_repeated_links_cost_the_same_with_much_provenance() -> None:
    """Comparado con una referencia de la misma ejecución, no con un tiempo fijo."""
    reference = _dup_links_seconds(0)
    heavy = _dup_links_seconds(1000)
    assert heavy < 2 * reference, (heavy, reference)


def test_repeated_entity_keeps_the_provenance_object() -> None:
    old = make_entity("rastro.Domain", "a.com", provenance=[prov(i) for i in range(1000)])
    st = new_state([old])
    run(st, ("add_entities", {"entities": [new("t", "rastro.Domain", "a.com", weight=5)]}))
    assert st.entities[old["id"]]["provenance"] is old["provenance"]


# --- candidatas con el mismo value_norm ---------------------------------------------------------


def _files(n: int, start: int = 0) -> list[dict[str, Any]]:
    return [
        new(f"t{i}", "rastro.File", "a.pdf", properties={"sha256": f"{i:064x}"})
        for i in range(start, start + n)
    ]


def test_scanning_candidates_is_charged_to_the_meter() -> None:
    n = 100
    meter = WorkMeter(10**12)
    with metering(meter):
        run(new_state(), ("add_entities", {"entities": _files(n)}))
    assert meter.used >= CANDIDATE_WORK * n * (n - 1) // 2


def test_many_unmergeable_twins_exhaust_the_budget() -> None:
    with metering(WorkMeter(CANDIDATE_WORK * 1000)), pytest.raises(WorkExceeded):
        run(new_state(), ("add_entities", {"entities": _files(100)}))


def test_existing_twins_are_charged_too() -> None:
    existing = [
        make_entity("rastro.File", "a.pdf", properties={"sha256": f"{i:064x}"}) for i in range(300)
    ]
    with metering(WorkMeter(CANDIDATE_WORK * 1000)), pytest.raises(WorkExceeded):
        run(new_state(existing), ("add_entities", {"entities": _files(10, start=1000)}))


def test_repeated_values_that_merge_cost_almost_nothing() -> None:
    meter = WorkMeter(10**12)
    items = [new(f"t{i}", "rastro.Domain", "a.com") for i in range(1000)]
    with metering(meter):
        run(new_state(), ("add_entities", {"entities": items}))
    assert meter.used < CANDIDATE_WORK * 1000 + 1_000_000


def test_candidates_keep_their_order() -> None:
    old = [
        make_entity("rastro.File", "a.pdf", properties={"sha256": f"{i:064x}"}) for i in range(5)
    ]
    st = new_state(list(reversed(old)))
    run(st, ("add_entities", {"entities": _files(3, start=100)}))
    got = [e["id"] for e in st.candidates("a.pdf")]
    assert got[:5] == sorted(e["id"] for e in old)  # misma fecha: por id
    assert len(got) == 8


# --- agente (append_only) y tipos personales ----------------------------------------------------


def _agent_state(entities: list[Any]) -> GraphState:
    st = new_state(entities)
    st.append_only = True
    return st


def _document(**kw: Any) -> dict[str, Any]:
    return new("d", "rastro.Document", "informe.docx", properties={"author": "Ana Prueba"}, **kw)


def test_agent_document_does_not_hide_inside_a_file() -> None:
    old = make_entity("rastro.File", "informe.docx")
    st = _agent_state([old])
    fx = run(st, ("add_entities", {"entities": [_document()]}))[0]
    eid, merged = id_maps(fx)["d"]
    assert not merged and eid != old["id"]
    assert st.entities[eid]["type_id"] == "rastro.Document"
    assert "author" not in st.entities[old["id"]]["properties"]


def test_user_document_still_upgrades_the_file() -> None:
    old = make_entity("rastro.File", "informe.docx")
    st = new_state([old])
    fx = run(st, ("add_entities", {"entities": [_document()]}))[0]
    assert id_maps(fx)["d"] == (old["id"], True)
    assert st.entities[old["id"]]["type_id"] == "rastro.Document"


def test_agent_still_merges_into_a_personal_entity() -> None:
    old = make_entity("rastro.Document", "informe.docx")
    st = _agent_state([old])
    fx = run(st, ("add_entities", {"entities": [_document()]}))[0]
    assert id_maps(fx)["d"] == (old["id"], True)
    st2 = _agent_state([old])
    item = new("f", "rastro.File", "informe.docx")
    assert id_maps(run(st2, ("add_entities", {"entities": [item]}))[0])["f"] == (old["id"], True)


def test_agent_same_category_upgrade_still_merges() -> None:
    """Solo se separa lo personal: una fusión con un tipo no personal sigue igual."""
    old = make_entity("rastro.File", "informe.docx")
    incoming = make_entity("rastro.File", "informe.docx")
    assert pick_target(CAT, incoming, [old], append_only=True) is old
