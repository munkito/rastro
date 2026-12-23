"""Cancelación de ejecuciones (F2-05, RNF-10)."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from helpers import no_server_error
from transform_fixtures import wait_run

OKC = (200, 202)  # el contrato no fija el código; sí el cuerpo {"status": "cancelled"}
ENDED = ("done", "error", "cancelled", "failed", "finished")


def cancel(api, rid):
    return api.post(f"/api/runs/{rid}/cancel")


def test_cancel_returns_cancelled(tg):
    """F2-05: cancelar una ejecución responde {"status": "cancelled"} (200 o 202)."""
    run = tg.ok()
    r = cancel(tg.g.api, run["id"])
    assert r.status_code in OKC, r.text
    assert r.json()["status"] == "cancelled"


def test_cancelled_run_reaches_a_terminal_state_with_no_stuck_jobs(tg):
    """F2-05: tras cancelar, la ejecución y todos sus jobs salen de queued/running."""
    run = tg.ok(eids=[tg.dom, tg.dom2])
    cancel(tg.g.api, run["id"])
    b = wait_run(tg.g.api, run["id"])
    assert b["status"] in ENDED
    for j in b["jobs"]:
        assert j["status"] not in ("queued", "running"), b


def test_cancel_twice_is_idempotent_or_conflict(tg):
    """F2-05: cancelar dos veces no da 5xx y el estado sigue siendo cancelled."""
    run = tg.ok()
    a = cancel(tg.g.api, run["id"])
    b = cancel(tg.g.api, run["id"])
    no_server_error(b)
    assert a.status_code in OKC
    assert b.status_code in (*OKC, 404, 409), b.text
    st = tg.g.api.get(f"/api/runs/{run['id']}").json()["status"]
    assert st in ("cancelled", "done", "error")


def test_cancel_finished_run_does_not_rewrite_history(tg):
    """F2-05: cancelar una ejecución ya terminada no la convierte en cancelled."""
    run = tg.ok()
    final = wait_run(tg.g.api, run["id"])["status"]
    if final == "cancelled":
        pytest.skip("terminó cancelada por otro motivo")
    r = cancel(tg.g.api, run["id"])
    no_server_error(r)
    assert r.status_code in (*OKC, 409), r.text
    after = tg.g.api.get(f"/api/runs/{run['id']}").json()
    assert after["status"] == final, (final, after["status"])


def test_cancel_finished_run_changes_no_job(tg):
    """F2-05: los jobs ya terminados conservan su estado y resultados tras un cancelar tardío."""
    run = tg.ok()
    before = wait_run(tg.g.api, run["id"])
    cancel(tg.g.api, run["id"])
    after = tg.g.api.get(f"/api/runs/{run['id']}").json()
    strip = lambda b: [(j["id"], j["status"], j["results"], j["error"]) for j in b["jobs"]]  # noqa: E731
    assert strip(before) == strip(after)


def test_concurrent_cancels_are_safe(tg):
    """F2-05: 15 cancelaciones simultáneas de la misma ejecución no dan 5xx y la dejan terminada."""
    run = tg.ok(eids=[tg.dom, tg.dom2])
    with ThreadPoolExecutor(15) as ex:
        rs = list(ex.map(lambda _: cancel(tg.g.api, run["id"]), range(15)))
    for r in rs:
        no_server_error(r)
        assert r.status_code in (*OKC, 409), r.text
    assert any(r.status_code in OKC for r in rs)
    assert wait_run(tg.g.api, run["id"])["status"] in ENDED


def test_cancel_racing_with_completion(tg):
    """F2-05: cancelar mientras el worker termina deja un estado coherente (failed <= finished <= total)."""
    run = tg.ok(eids=[tg.dom, tg.dom2])
    with ThreadPoolExecutor(6) as ex:
        rs = list(ex.map(lambda _: cancel(tg.g.api, run["id"]), range(6)))
    for r in rs:
        no_server_error(r)
    b = wait_run(tg.g.api, run["id"])
    # `finished` cuenta todos los jobs cerrados, fallidos incluidos (worker/execute.py, finish): la suma
    # solo cuadraba si no fallaba ninguno, y con el equipo cargado el DoH de pruebas a veces no llega.
    assert b["failed"] <= b["finished"] <= b["total"]
    assert b["status"] in ENDED


def test_cancel_one_run_does_not_touch_another(tg):
    """F2-05: cancelar una ejecución no cancela las demás del mismo grafo."""
    a, b = tg.ok(), tg.ok(eids=[tg.dom2])
    cancel(tg.g.api, a["id"])
    assert wait_run(tg.g.api, b["id"])["status"] != "cancelled"


def test_cancel_same_run_from_two_users_races(tg, analyst, analyst2):
    """F2-05: dos usuarios con permiso cancelando a la vez no producen 5xx."""
    from helpers import add_member

    add_member(analyst.api, tg.case["id"], analyst2.id, "editor")
    run = tg.ok()
    with ThreadPoolExecutor(2) as ex:
        rs = list(ex.map(lambda api: cancel(api, run["id"]), [analyst.api, analyst2.api]))
    for r in rs:
        no_server_error(r)
        assert r.status_code in (*OKC, 409)


def test_cancel_takes_no_body_and_ignores_garbage(tg):
    """RNF-01: un cuerpo arbitrario en el cancelar no rompe ni cambia el resultado."""
    run = tg.ok()
    r = tg.g.api.post(f"/api/runs/{run['id']}/cancel", json={"status": "done", "x": [1] * 1000})
    no_server_error(r)
    assert r.status_code in (*OKC, 422)
    if r.status_code in OKC:
        assert r.json()["status"] == "cancelled"


def test_cancelled_run_does_not_apply_late_results(tg):
    """F2-05: tras cancelar, la ejecución no aplica resultados nuevos al grafo una vez terminada."""
    run = tg.ok()
    cancel(tg.g.api, run["id"])
    b = wait_run(tg.g.api, run["id"])
    n1 = len(tg.g.state()["entities"])
    import time

    time.sleep(3)
    assert len(tg.g.state()["entities"]) == n1, b


def test_deleting_case_with_active_run_is_not_a_500(tg, admin):
    """F2-05 / F0: borrar un caso (204) con una ejecución en marcha no da 5xx (sin interbloqueo con el worker)."""
    run = tg.ok(eids=[tg.dom, tg.dom2])
    r = admin.delete(f"/api/cases/{tg.case['id']}", params={"confirm": tg.case["name"]})
    no_server_error(r)
    assert r.status_code == 204, r.text
    assert admin.get(f"/api/runs/{run['id']}").status_code == 404
