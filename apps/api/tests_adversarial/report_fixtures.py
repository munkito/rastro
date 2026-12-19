"""Fixtures de las pruebas de informes F4b: un caso con un grafo de 2.001 entidades y otro pequeño."""

import pytest
from graph_helpers import G, delete
from helpers import case_payload
from report_helpers import fill, member, seed


@pytest.fixture(scope="module")
def big(admin, analyst):
    """Caso propio con un grafo de 2.001 entidades (una más que el tope) y otro pequeño."""
    r = analyst.api.post("/api/cases", json=case_payload())
    assert r.status_code == 201, r.text
    case = r.json()
    gb = analyst.api.post(f"/api/cases/{case['id']}/graphs", json={"name": "grande"}).json()
    gs = analyst.api.post(f"/api/cases/{case['id']}/graphs", json={"name": "pequeno"}).json()
    big_g = G(analyst.api, case["id"], gb["id"])
    small_g = G(analyst.api, case["id"], gs["id"])
    ids = fill(big_g, 2001)
    assert len(ids) == 2001
    yield {"case": case, "big": big_g, "small": small_g, "ids": ids}
    admin.delete(f"/api/cases/{case['id']}", params={"confirm": case["name"]})


@pytest.fixture
def u(big, analyst, make_user):
    """Analista nuevo con acceso al caso grande (el cupo «una a la vez» es por usuario)."""
    return member(make_user, analyst, big["case"]["id"])


@pytest.fixture
def small(big, u):
    """Grafo pequeño con 3 entidades y su analista."""
    ids = seed(big["small"])
    yield big["small"], ids
    big["small"].ok([delete(entity_ids=ids)])
