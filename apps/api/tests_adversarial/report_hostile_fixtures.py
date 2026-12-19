"""Fixtures de las pruebas de informes hostiles: listener «interno», caso y grafos de prueba."""

import pytest
from graph_helpers import G, add_links, ent, lnk
from helpers import case_payload, rand_name
from report_hostile_helpers import Listener


@pytest.fixture(scope="module")
def listener():
    srv = Listener()
    assert srv.reachable(), f"el listener {srv.base} no responde en la IP del puente"
    yield srv
    srv.close()


@pytest.fixture(scope="module")
def rcase(admin, analyst, listener):
    """Caso con nombre y finalidad hostiles (HTML, CSS y URL interna)."""
    name = f"<b>caso</b>&amp;{rand_name('rc')}"
    purpose = (
        f'<img src="{listener.base}/purpose.png"> </p></div><style>@import url({listener.base}/p.css)'
        "</style> finalidad & 'comillas' \"dobles\""
    )
    r = analyst.api.post("/api/cases", json=case_payload(name=name, purpose=purpose))
    assert r.status_code == 201, r.text
    case = r.json()
    yield case
    admin.delete(f"/api/cases/{case['id']}", params={"confirm": case["name"]})


@pytest.fixture
def new_graph(rcase, analyst, admin):
    """Fábrica de grafos nuevos del caso hostil; los borra al final."""
    made = []

    def _make(name=None):
        r = analyst.api.post(
            f"/api/cases/{rcase['id']}/graphs", json={"name": name or rand_name("rg")}
        )
        assert r.status_code == 201, r.text
        gr = r.json()
        made.append(gr["id"])
        return G(analyst.api, rcase["id"], gr["id"])

    yield _make
    for gid in made:
        admin.delete(f"/api/graphs/{gid}")


@pytest.fixture
def small_graph(new_graph):
    """Grafo con dos entidades y un enlace (para probar el PNG y las opciones)."""
    g = new_graph()
    ids, _ = g.add(
        ent("a", "rastro.Phrase", "alfa-PNGTEST"), ent("b", "rastro.Phrase", "beta-PNGTEST")
    )
    g.ok([add_links(lnk("l", ids["a"], ids["b"], label="enlaza"))])
    return g
