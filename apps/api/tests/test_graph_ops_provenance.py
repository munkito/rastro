"""Procedencia en las altas de un transform (F2-09): `_provenance` solo llega desde el worker."""

from typing import Any

import pytest
from pydantic import ValidationError

from rastro_api.core.graph.model import MAX_PROVENANCE_PER_OBJECT
from rastro_api.core.graph.schemas import OpsIn
from tests.graph_helpers import make_entity
from tests.test_graph_ops_pure import id_maps, new, new_state, run


def prov(pid: str) -> dict[str, Any]:
    return {"id": pid, "transform_id": "core.dns.a", "transform_version": "1.0.0"}


def test_alta_nueva_lleva_su_procedencia_y_no_es_manual() -> None:
    st = new_state([make_entity("rastro.Domain", "ejemplo.com", id="e1")])
    [fx] = run(
        st,
        (
            "add_entities",
            {"entities": [new("t1", "rastro.IPv4Address", "192.0.2.1", _provenance=[prov("p1")])]},
        ),
    )
    ent = next(f["entity"] for f in fx if f["kind"] == "entity_upsert")
    assert ent["provenance"] == [prov("p1")]
    [fx2] = run(
        st,
        (
            "add_links",
            {
                "links": [
                    {
                        "tmp_id": "l1",
                        "source_id": "e1",
                        "target_id": id_maps(fx)["t1"][0],
                        "label": "A",
                        "_provenance": [prov("p2")],
                    }
                ]
            },
        ),
    )
    link = next(f["link"] for f in fx2 if f["kind"] == "link_upsert")
    assert link["provenance"] == [prov("p2")] and link["manual"] is False


def test_al_fundirse_suma_la_procedencia() -> None:
    old = make_entity("rastro.Domain", "ejemplo.com", id="e1")
    old["provenance"] = [prov("p0")]
    st = new_state([old])
    [fx] = run(
        st,
        (
            "add_entities",
            {"entities": [new("t1", "rastro.Domain", "EJEMPLO.com", _provenance=[prov("p1")])]},
        ),
    )
    ent = next(f["entity"] for f in fx if f["kind"] == "entity_upsert")
    assert [p["id"] for p in ent["provenance"]] == ["p0", "p1"]


def test_enlace_repetido_suma_la_procedencia() -> None:
    st = new_state(
        [
            make_entity("rastro.Domain", "a.com", id="a"),
            make_entity("rastro.Domain", "b.com", id="b"),
        ]
    )
    run(
        st,
        (
            "add_links",
            {"links": [{"tmp_id": "l1", "source_id": "a", "target_id": "b", "label": "x"}]},
        ),
    )
    [fx] = run(
        st,
        (
            "add_links",
            {
                "links": [
                    {
                        "tmp_id": "l2",
                        "source_id": "a",
                        "target_id": "b",
                        "label": "x",
                        "_provenance": [prov("p9")],
                    }
                ]
            },
        ),
    )
    link = next(f["link"] for f in fx if f["kind"] == "link_upsert")
    assert link["count"] == 2 and link["provenance"] == [prov("p9")]


def test_la_api_no_acepta_procedencia_del_cliente() -> None:
    body = {
        "base_version": 0,
        "ops": [
            {
                "op_id": "00000000-0000-0000-0000-000000000001",
                "type": "add_entities",
                "payload": {
                    "entities": [new("t1", "rastro.Domain", "x.com", _provenance=[prov("p")])]
                },
            }
        ],
    }
    with pytest.raises(ValidationError):
        OpsIn.model_validate(body)


def test_la_procedencia_por_objeto_tiene_tope_en_el_motor() -> None:
    cap = MAX_PROVENANCE_PER_OBJECT
    many = [prov(f"p{i}") for i in range(cap + 500)] + [prov("p0")]  # con un repetido
    st = new_state([make_entity("rastro.Domain", "ejemplo.com", id="e1")])
    [fx] = run(
        st,
        (
            "add_entities",
            {"entities": [new("t1", "rastro.IPv4Address", "192.0.2.1", _provenance=many)]},
        ),
    )
    ent = next(f["entity"] for f in fx if f["kind"] == "entity_upsert")
    ids = [p["id"] for p in ent["provenance"]]
    assert len(ids) == cap and len(set(ids)) == cap and ids[-1] == f"p{cap + 499}"
    [fx2] = run(
        st,
        (
            "add_entities",
            {"entities": [new("t2", "rastro.Domain", "ejemplo.com", _provenance=many)]},
        ),
    )
    merged = next(f["entity"] for f in fx2 if f["kind"] == "entity_upsert")
    assert len(merged["provenance"]) == cap
    [fx3] = run(
        st,
        (
            "add_links",
            {
                "links": [
                    {
                        "tmp_id": "l1",
                        "source_id": "e1",
                        "target_id": id_maps(fx)["t1"][0],
                        "label": "A",
                        "_provenance": many,
                    }
                ]
            },
        ),
    )
    link = next(f["link"] for f in fx3 if f["kind"] == "link_upsert")
    assert len(link["provenance"]) == cap
