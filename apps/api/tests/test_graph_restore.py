"""`restore` solo recrea estados registrados en este grafo (F1-09, F1.md §3.1). Sin BD."""

from typing import Any

import pytest

from rastro_api.core.graph.state import NeedMore
from rastro_api.core.graph.validate import Problem
from tests.graph_helpers import T0, T1, make_entity, make_link, seq_id
from tests.test_graph_ops_pure import new_state, run

FORGED = "2001-01-01T00:00:00.000000+00:00"


def _kind(op: tuple[str, dict[str, Any]], *, entities: Any = None, links: Any = None) -> str:
    with pytest.raises(Problem) as err:
        run(new_state(entities or [], links or []), op)
    return err.value.kind


def restore(entities: list[Any] = (), links: list[Any] = ()) -> tuple[str, dict[str, Any]]:  # type: ignore[assignment]
    return ("restore", {"entities": list(entities), "links": list(links)})


def test_never_existed_is_not_restorable() -> None:
    ghost = make_entity("rastro.Domain", "inventada.com", created_by="admin")
    assert _kind(restore([ghost])) == "not_restorable"
    with pytest.raises(Problem) as err:
        run(new_state(), restore([{**ghost, "id": "no-es-uuid"}]))
    assert err.value.kind == "not_restorable"
    assert err.value.loc == ("ops", 0, "payload", "entities", 0, "id")


@pytest.mark.parametrize(
    "forged", [{"created_by": "director"}, {"created_at": FORGED}, {"value": "otro.com"}]
)
def test_forged_entity_fields_are_rejected(forged: dict[str, Any]) -> None:
    a = make_entity("rastro.Domain", "a.com")
    st = new_state(records={("entity", a["id"]): [a]})
    with pytest.raises(Problem) as err:
        run(st, restore([{**a, **forged}]))
    assert err.value.kind == "not_restorable"


def test_server_fields_come_from_the_record() -> None:
    a = make_entity("rastro.Domain", "a.com", created_by="ana", created_at=T0)
    st = new_state(records={("entity", a["id"]): [a]})
    sent = {k: a[k] for k in ("id", "type_id", "value")}  # sin autor ni fecha
    sent["value_norm"] = "otro.com"  # se recalcula: no se compara
    sent["updated_at"] = FORGED  # es la hora actual: no se compara
    run(st, restore([sent]))
    e = st.entities[a["id"]]
    assert (e["created_by"], e["created_at"], e["updated_at"]) == ("ana", T0, T1)
    assert e["value_norm"] == "a.com"


def test_created_at_matches_in_any_iso_form() -> None:
    a = make_entity("rastro.Domain", "a.com", created_at=T0)
    st = new_state(records={("entity", a["id"]): [a]})
    run(st, restore([{**a, "created_at": T0.replace("+00:00", "Z")}]))
    assert st.entities[a["id"]]["created_at"] == T0


def test_picks_the_latest_matching_state() -> None:
    old = make_entity("rastro.Domain", "a.com", note="vieja")
    new = {**old, "note": "nueva"}
    st = new_state(records={("entity", old["id"]): [old, new]})
    run(st, restore([{k: old[k] for k in ("id", "type_id", "value")}]))
    assert st.entities[old["id"]]["note"] == "nueva"
    st = new_state(records={("entity", old["id"]): [old, new]})
    run(st, restore([old]))
    assert st.entities[old["id"]]["note"] == "vieja"


def test_forged_link_count_or_manual_is_rejected() -> None:
    a, b = make_entity("rastro.Domain", "a.com"), make_entity("rastro.Domain", "b.com")
    lk = make_link(a, b, count=2)
    for forged in ({"count": 999_999}, {"manual": False}, {"target_id": seq_id()}):
        st = new_state([a, b], records={("link", lk["id"]): [lk]})
        with pytest.raises(Problem) as err:
            run(st, restore(links=[{**lk, **forged}]))
        assert err.value.kind == "not_restorable"


def test_link_restores_to_an_earlier_state_deleted_in_the_same_batch() -> None:
    """Deshacer una fusión: el enlace reasignado se borra y se restaura con sus extremos de antes
    (el `before` de su `link_upsert`), aunque su último borrado sea de este mismo lote."""
    a, b, c = (make_entity("rastro.Domain", f"{n}.com") for n in "abc")
    before = make_link(a, b)
    now = {**before, "source_id": c["id"]}
    st = new_state([a, b, c], [now], records={("link", before["id"]): [before]})
    run(st, ("delete", {"entity_ids": [], "link_ids": [now["id"]]}), restore(links=[before]))
    assert st.links[before["id"]] == before


def test_entity_deleted_earlier_in_the_batch_can_be_restored() -> None:
    a = make_entity("rastro.Domain", "a.com", created_by="ana")
    st = new_state([a])
    run(st, ("delete", {"entity_ids": [a["id"]], "link_ids": []}), restore([a]))
    assert st.entities[a["id"]]["created_by"] == "ana"


def test_existing_id_is_already_exists_not_restorable() -> None:
    a = make_entity("rastro.Domain", "a.com")
    assert _kind(restore([a]), entities=[a]) == "already_exists"


def test_records_are_loaded_lazily() -> None:
    a = make_entity("rastro.Domain", "a.com")
    with pytest.raises(NeedMore) as need:
        run(new_state(complete=False), restore([a]))
    assert a["id"] in need.value.entities | need.value.records
