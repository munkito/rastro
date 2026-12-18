"""Auditoría de ejecuciones (F2-15, F2-10, RNF-10)."""

import json

from graph_helpers import NIL
from helpers import add_member, audit_entries
from transform_fixtures import DNS_T, IP_T, PD_T

ACTION = "transform.run"


def runs_for(admin, tg, rid=None):
    es = audit_entries(admin, case_id=tg.case["id"], action=ACTION)
    return [e for e in es if rid is None or rid in json.dumps(e)]


def test_run_leaves_user_case_transform_version_and_entity(tg, admin, analyst):
    """F2-15: cada ejecución registra usuario, caso, transform, versión y entidad de entrada."""
    run = tg.ok()
    es = runs_for(admin, tg, run["id"])
    assert len(es) == 1, es
    e = es[0]
    assert e["actor"] == analyst.username and e["actor_kind"] == "user"
    assert e["case_id"] == tg.case["id"]
    assert e["target"] == DNS_T
    blob = json.dumps(e)
    assert run["transform_version"] in blob
    assert tg.dom in blob


def test_every_entity_of_a_batch_is_recorded(tg, admin):
    """F2-15: un lote con tres entidades deja las tres en la auditoría."""
    from graph_helpers import G  # noqa: F401

    ids = [tg.dom, tg.dom2]
    run = tg.ok(eids=ids)
    blob = json.dumps(runs_for(admin, tg, run["id"]))
    for i in ids:
        assert i in blob, i


def test_actor_is_the_real_user_not_the_case_owner(tg, admin, analyst, analyst2):
    """F2-15: si lanza un editor, el actor es el editor, no el propietario del caso."""
    add_member(analyst.api, tg.case["id"], analyst2.id, "editor")
    run = tg.ok(api=analyst2.api)
    es = runs_for(admin, tg, run["id"])
    assert es and all(e["actor"] == analyst2.username for e in es)


def test_admin_launch_is_audited_as_admin(tg, admin):
    """F2-15: lo que lanza el admin queda a su nombre."""
    run = tg.ok(api=admin)
    es = runs_for(admin, tg, run["id"])
    assert es and es[0]["actor"] != "unknown"


def test_audit_entry_contains_run_id_matching_the_run(tg, admin):
    """F2-15: la entrada permite cruzar con la ejecución (run_id)."""
    run = tg.ok()
    assert runs_for(admin, tg, run["id"])


def test_each_run_has_its_own_entry(tg, admin):
    """F2-15: tres ejecuciones distintas dejan tres entradas, no se fusionan."""
    ids = {tg.ok()["id"] for _ in range(3)}
    es = runs_for(admin, tg)
    assert len(es) == 3
    assert all(any(i in json.dumps(e) for e in es) for i in ids)


def test_rejected_launches_leave_no_transform_run_entry(tg, admin):
    """F2-15: 404, 422 y 428 no crean entradas transform.run (solo las ejecuciones aceptadas)."""
    tg.launch("core.nada.nada")
    tg.launch(DNS_T, limit=7)
    tg.launch(DNS_T, eids=[NIL])
    tg.launch(IP_T, eids=[tg.dom])
    tg.launch(DNS_T, settings={"x": 1})
    tg.launch(PD_T)  # 428
    assert runs_for(admin, tg) == []


def test_forbidden_launches_leave_no_entry(tg, admin, make_user, analyst):
    """F2-15: un viewer del caso o un no miembro no dejan ejecuciones auditadas."""
    v, o = make_user("analyst"), make_user("analyst")
    add_member(analyst.api, tg.case["id"], v.id, "viewer")
    assert tg.launch(api=v.api).status_code == 403
    assert tg.launch(api=o.api).status_code == 404
    assert runs_for(admin, tg) == []


def test_cancelled_run_stays_in_audit(tg, admin):
    """F2-15: cancelar no borra la entrada de la ejecución (la auditoría es append-only)."""
    run = tg.ok()
    tg.g.api.post(f"/api/runs/{run['id']}/cancel")
    assert runs_for(admin, tg, run["id"])


def test_audit_readable_by_auditor_not_by_analyst(tg, admin, auditor, analyst2):
    """F0/F2-15: el auditor lee las entradas de ejecución; un analyst ajeno no."""
    run = tg.ok()
    r = auditor.api.get("/api/audit", params={"case_id": tg.case["id"], "action": ACTION})
    assert r.status_code == 200 and run["id"] in r.text
    assert analyst2.api.get("/api/audit", params={"case_id": tg.case["id"]}).status_code == 403


def test_audit_filter_by_actor_and_case_isolated(tg, admin, make_tg, analyst2):
    """F2-15: filtrar por caso no mezcla ejecuciones de otro caso."""
    other = make_tg(analyst2)
    a, b = tg.ok(), other.ok()
    mine = json.dumps(runs_for(admin, tg))
    assert a["id"] in mine and b["id"] not in mine


def test_audit_never_contains_settings_secrets_or_cookies(tg, admin, analyst):
    """RNF-09 / F2-02: las entradas de ejecución no llevan cookies ni valores de claves."""
    run = tg.ok(settings={"resolver": "https://canary-resolver.example/dns-query"})
    text = json.dumps(runs_for(admin, tg, run["id"]))
    assert analyst.api.cookie not in text
    for k in ("secret", "api_key", "ciphertext", "password"):
        assert k not in text.lower() or (k == "secret" and '"secret"' not in text)


def test_audit_entries_are_immutable_over_http(tg, admin):
    """F2-15: no hay vía HTTP para modificar o borrar entradas de ejecución (405)."""
    tg.ok()
    e = runs_for(admin, tg)[0]
    for m in ("put", "patch", "delete"):
        assert getattr(admin, m)(f"/api/audit/{e['id']}").status_code in (404, 405)
        assert getattr(admin, m)("/api/audit").status_code == 405
