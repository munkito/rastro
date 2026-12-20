"""Fixtures del grafo F1: un caso por módulo y un grafo nuevo por prueba."""

import pytest
from graph_helpers import G
from helpers import add_member, case_payload


@pytest.fixture(scope="module")
def gcase(admin, analyst):
    r = analyst.api.post("/api/cases", json=case_payload())
    assert r.status_code == 201, r.text
    case = r.json()
    yield case
    admin.delete(f"/api/cases/{case['id']}", params={"confirm": case["name"]})


@pytest.fixture
def g(gcase, analyst, admin):
    r = analyst.api.post(f"/api/cases/{gcase['id']}/graphs", json={"name": f"g-{id(object())}"})
    assert r.status_code == 201, r.text
    gr = r.json()
    yield G(analyst.api, gcase["id"], gr["id"])
    # Un grafo de 20.000 entidades puede tardar más de 60 s en borrarse (diagnóstico en
    # CHANGELOG, 20/12; borrado por lotes en F8): la limpieza tiene más margen.
    admin.delete(f"/api/graphs/{gr['id']}", timeout=300)


@pytest.fixture
def g2(gcase, analyst, admin):
    """Otro grafo del mismo caso (aislamiento entre grafos)."""
    r = analyst.api.post(f"/api/cases/{gcase['id']}/graphs", json={"name": f"h-{id(object())}"})
    assert r.status_code == 201, r.text
    gr = r.json()
    yield G(analyst.api, gcase["id"], gr["id"])
    admin.delete(f"/api/graphs/{gr['id']}")


@pytest.fixture
def team(gcase, analyst, analyst2, viewer, auditor):
    """Miembros del caso: analyst2 como editor, viewer (rol global) como editor, auditor como editor."""
    add_member(analyst.api, gcase["id"], analyst2.id, "editor")
    add_member(analyst.api, gcase["id"], viewer.id, "editor")
    add_member(analyst.api, gcase["id"], auditor.id, "editor")
    return {"editor": analyst2, "globalviewer": viewer, "auditor": auditor}
