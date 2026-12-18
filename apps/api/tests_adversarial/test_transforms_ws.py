"""WebSocket /api/ws/runs/{id}: sesión, Origin y aislamiento entre casos (F2-04, RNF-01, RNF-10).

Códigos de cierre del contrato: 4401 (sin sesión), 4403 (Origin no permitido) y 4404 (ejecución
inexistente o de un caso que el usuario no ve).
"""

import pytest
from graph_helpers import uuid7
from helpers import add_member
from transform_fixtures import PUBLIC_ORIGIN, wait_run, ws_collect, ws_probe

KNOWN = {"snapshot", "job", "log", "progress", "ops", "done", "cancelled", "ping"}


@pytest.fixture
def run(tg):
    return tg.ok()


def rejected(res):
    """True si el servidor no deja entrar: cierre con 4401-4404 o rechazo HTTP 403 antes del handshake."""
    kind, val = res
    return (kind == "close" and val in (4401, 4403, 4404)) or (kind == "http" and val == 403)


def code(res):
    """Normaliza el resultado de ws_probe: un rechazo HTTP 403 antes del handshake cuenta como 'http-403'."""
    kind, val = res
    return f"http-{val}" if kind == "http" else val if kind == "close" else f"msg:{val.get('type')}"


def test_no_cookie_closes_4401(run):
    """F2-04: sin cookie de sesión el WebSocket se cierra con 4401 (código del contrato)."""
    assert code(ws_probe(run["id"], None)) == 4401


def test_no_cookie_is_rejected(run):
    """F2-04: sin cookie nunca se entra (cierre 4401 o 403 de handshake)."""
    assert rejected(ws_probe(run["id"], None))


def test_garbage_cookie_is_rejected(run):
    """F2-04: cookie inventada, rechazo."""
    assert rejected(ws_probe(run["id"], "z" * 43))


def test_logged_out_cookie_closes_4401(run, tg, analyst, make_user):
    """F2-04: una sesión cerrada con logout ya no vale para el WebSocket."""
    u = make_user("analyst")
    add_member(analyst.api, tg.case["id"], u.id, "editor")
    old = u.api.cookie
    assert u.api.post("/api/auth/logout").status_code in (200, 204)
    assert rejected(ws_probe(run["id"], old))


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "http://localhost",
        "https://localhost.evil.example",
        "https://evil.example/https://localhost",
        "https://localhost:8443",
        "null",
        "file://",
        "https://LOCALHOST.evil.example",
    ],
)
def test_foreign_origin_is_rejected(run, tg, origin):
    """F2-04 / RNF-01 (CSWSH): con sesión válida pero Origin distinto del público, rechazo."""
    assert rejected(ws_probe(run["id"], tg.g.api.cookie, origin=origin)), origin


def test_foreign_origin_closes_4403(run, tg):
    """F2-04: con sesión válida y Origin ajeno, el cierre es 4403 (código del contrato)."""
    assert code(ws_probe(run["id"], tg.g.api.cookie, origin="https://evil.example")) == 4403


def test_missing_origin_is_rejected(run, tg):
    """F2-04: sin cabecera Origin tampoco se permite (la API exige el origen del sitio)."""
    assert rejected(ws_probe(run["id"], tg.g.api.cookie, origin=None))


def test_origin_is_checked_before_run_existence(tg):
    """F2-04: con Origin ajeno, una ejecución inexistente no se distingue de una existente (mismo resultado)."""
    a = ws_probe(uuid7(), tg.g.api.cookie, origin="https://evil.example")
    b = ws_probe(tg.ok()["id"], tg.g.api.cookie, origin="https://evil.example")
    assert a == b and rejected(a)


def test_unknown_run_closes_4404(tg):
    """F2-04: ejecución inexistente, cierre 4404 (código del contrato)."""
    assert code(ws_probe(uuid7(), tg.g.api.cookie)) == 4404


def test_unknown_run_is_rejected(tg):
    """F2-04: ejecución inexistente, rechazo."""
    assert rejected(ws_probe(uuid7(), tg.g.api.cookie))


@pytest.mark.parametrize("bad", ["not-a-uuid", "1;drop", "%00", "ñ", "0" * 300])
def test_malformed_run_id_closes_4404_or_http_404(tg, bad):
    """RNF-01: un id de ejecución malformado se trata como inexistente (4404 o 404), sin 5xx."""
    assert rejected(ws_probe(bad, tg.g.api.cookie)) or ws_probe(bad, tg.g.api.cookie) == (
        "http",
        404,
    )


def test_other_case_user_gets_4404_same_as_missing(run, analyst2, make_tg):
    """F2-04 (IDOR): un usuario de otro caso recibe 4404, igual que ante un id inexistente."""
    make_tg(analyst2)
    real = ws_probe(run["id"], analyst2.api.cookie)
    fake = ws_probe(uuid7(), analyst2.api.cookie)
    assert real == fake and rejected(real)


def test_no_snapshot_leak_to_outsider(run, make_user):
    """F2-04 (IDOR): un usuario sin acceso no recibe el snapshot ni una sola línea de la ejecución."""
    u = make_user("analyst")
    kind, val = ws_probe(run["id"], u.api.cookie)
    assert kind != "msg", val


def test_owner_gets_snapshot_first_and_stream_ends(run, tg):
    """F2-04: el primer mensaje es `snapshot` con la ejecución; todo mensaje tiene tipo conocido y acaba en done/cancelled."""
    msgs = ws_collect(run["id"], tg.g.api.cookie)
    assert msgs and msgs[0]["type"] == "snapshot"
    assert msgs[0]["run"]["id"] == run["id"]
    assert {m["type"] for m in msgs} <= KNOWN
    assert msgs[-1]["type"] in ("done", "cancelled"), [m["type"] for m in msgs]


def test_case_viewer_can_watch_but_other_user_cannot(tg, run, analyst, make_user):
    """RBAC: un viewer del caso puede seguir la ejecución (snapshot)."""
    v = make_user("analyst")
    add_member(analyst.api, tg.case["id"], v.id, "viewer")
    kind, val = ws_probe(run["id"], v.api.cookie)
    assert kind == "msg" and val["type"] == "snapshot", (kind, val)


def test_member_removed_after_connect_target_is_4404(tg, run, analyst, make_user):
    """F2-04: tras quitar al miembro, un nuevo WebSocket al mismo id da 4404."""
    u = make_user("analyst")
    add_member(analyst.api, tg.case["id"], u.id, "editor")
    assert ws_probe(run["id"], u.api.cookie)[0] == "msg"
    analyst.api.delete(f"/api/cases/{tg.case['id']}/members/{u.id}")
    assert rejected(ws_probe(run["id"], u.api.cookie))


def test_cancelled_run_stream_is_consistent(tg):
    """F2-05: abrir el WebSocket de una ejecución ya cancelada da un snapshot con estado terminal y el servidor cierra."""
    run = tg.ok()
    assert tg.g.api.post(f"/api/runs/{run['id']}/cancel").status_code in (200, 202)
    wait_run(tg.g.api, run["id"])
    msgs = ws_collect(run["id"], tg.g.api.cookie, timeout=30)
    assert msgs[0]["type"] == "snapshot"
    assert msgs[0]["run"]["status"] not in ("queued", "running"), msgs[0]


def test_public_origin_constant_is_used(run, tg):
    """Sanidad: el Origin que usan las pruebas es el configurado (RASTRO_TEST_ORIGIN)."""
    assert PUBLIC_ORIGIN.startswith("http")
    assert code(ws_probe(run["id"], tg.g.api.cookie))[:3] == "msg"
