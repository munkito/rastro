"""Registro de auditoría append-only (F0-10, F0-05, RNF-01)."""

import json
import re
from datetime import datetime

import pytest
from helpers import (
    Api,
    add_member,
    audit_entries,
    bad_login,
    case_payload,
    login,
    no_server_error,
    rand_name,
)


def find(entries, action, **match):
    return [
        e for e in entries if e["action"] == action and all(e.get(k) == v for k, v in match.items())
    ]


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE", "POST"])
def test_audit_collection_rejects_mutating_methods(admin, method):
    """F0-10: no existe ruta para modificar/borrar/crear entradas: 405 en /api/audit."""
    r = admin.request(method, "/api/audit", json={"action": "falsa"})
    assert r.status_code == 405, (method, r.status_code)


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE", "POST"])
def test_audit_item_routes_do_not_exist_or_do_nothing(admin, method):
    """F0-10: ni siquiera por id de entrada se puede mutar (404/405, nunca 2xx)."""
    e = audit_entries(admin, limit=1)[0]
    for path in (f"/api/audit/{e['id']}", f"/api/audit?before_id={e['id']}"):
        r = admin.request(method, path, json={"action": "x"})
        assert r.status_code in (404, 405), (method, path, r.status_code)
    assert audit_entries(admin, limit=1)[0]["id"] == e["id"]


def test_audit_mutations_by_auditor_and_anonymous_also_refused(auditor):
    """F0-10/F0-07: el auditor tampoco puede borrar; los métodos de escritura jamás dan 2xx."""
    for m in ("PUT", "PATCH", "DELETE", "POST"):
        assert auditor.api.request(m, "/api/audit", json={}).status_code in (403, 405)
        assert Api().request(m, "/api/audit", json={}).status_code in (401, 403, 405)


def test_audit_read_permissions(admin, analyst, viewer, auditor):
    """F0-07: admin y auditor leen la auditoría; analyst y viewer 403; sin sesión 401."""
    assert admin.get("/api/audit").status_code == 200
    assert auditor.api.get("/api/audit").status_code == 200
    assert analyst.api.get("/api/audit").status_code == 403
    assert viewer.api.get("/api/audit").status_code == 403
    assert Api().get("/api/audit").status_code == 401


def test_case_owner_and_editor_cannot_read_case_audit(analyst, analyst2, make_case):
    """F0-07: ser owner del caso no da acceso a la auditoría (ni filtrando por case_id)."""
    c = make_case(analyst)
    assert analyst.api.get("/api/audit", params={"case_id": c["id"]}).status_code == 403


def test_login_and_failed_login_are_audited_with_actor(admin, make_user):
    """F0-10: auth.login y auth.login_failed aparecen con el actor correcto y sin contraseñas."""
    u = make_user(do_login=False)
    wrong = "Contraseña-Incorrecta-" + rand_name("zz")
    assert bad_login(u.username, wrong).status_code == 401
    assert login(u.username, u.password)[0].status_code == 200
    es = audit_entries(admin, actor=u.username)
    assert find(es, "auth.login", actor=u.username), "falta auth.login"
    assert find(es, "auth.login_failed", actor=u.username), "falta auth.login_failed"
    blob = json.dumps(audit_entries(admin))
    assert wrong not in blob and u.password not in blob


def test_failed_login_for_unknown_user_is_audited_without_secret(admin):
    """F0-10: un intento con usuario inexistente queda registrado y la contraseña no aparece."""
    # Ajuste explicado (auditoría de seguridad, 17/12/2026): el nombre inexistente ya no se
    # guarda (F8: suele ser una contraseña tecleada en el campo equivocado). Se exige que el
    # intento quede registrado con actor «unknown» y que ni el nombre ni la contraseña aparezcan.
    name, pw = rand_name("fantasma"), "Secreta-Fantasma-" + rand_name("p")
    before = {e["id"] for e in audit_entries(admin, action="auth.login_failed", actor="unknown")}
    assert bad_login(name, pw).status_code == 401
    es = audit_entries(admin)
    new = [e for e in audit_entries(admin, action="auth.login_failed", actor="unknown")]
    assert any(e["id"] not in before for e in new), "intento fallido sin registrar"
    assert pw not in json.dumps(es)
    assert name not in json.dumps(es), "el nombre inexistente quedó guardado en la auditoría"


def test_totp_values_never_in_audit(admin, mfa_user):
    """F0-05/F0-10: el código TOTP (válido o no) y el secreto MFA no aparecen en ninguna entrada."""
    bad_login(mfa_user.username, mfa_user.password, totp="918273")
    from helpers import login_totp

    r, _, good = login_totp(mfa_user)
    assert r.status_code == 200
    es = audit_entries(admin, actor=mfa_user.username)
    assert es
    for e in es:
        s = json.dumps({"target": e["target"], "details": e["details"]})
        for code in ("918273", good, mfa_user.secret):
            assert not re.search(rf"(?<![0-9A-Za-z]){re.escape(code)}(?![0-9A-Za-z])", s), (
                e["action"],
                "contiene un secreto",
            )


def test_case_created_and_deleted_audited_and_survive_deletion(admin, analyst, make_case):
    """F0-09/F0-10: case.created y case.deleted salen con actor y case_id, y no se borran al borrar el caso."""
    c = make_case(analyst)
    assert (
        analyst.api.delete(f"/api/cases/{c['id']}", params={"confirm": c["name"]}).status_code
        == 204
    )
    es = audit_entries(admin, actor=analyst.username)
    created = [
        e
        for e in es
        if e["action"] == "case.created" and (e["case_id"] == c["id"] or c["id"] in json.dumps(e))
    ]
    deleted = [
        e
        for e in es
        if e["action"] == "case.deleted" and (e["case_id"] == c["id"] or c["id"] in json.dumps(e))
    ]
    assert created, "case.created desaparecido (¿cascada al borrar el caso?)"
    assert deleted, "case.deleted no registrado"
    assert created[0]["actor_kind"] == "user" and deleted[0]["actor"] == analyst.username


def test_failed_delete_does_not_log_case_deleted(admin, analyst, make_case):
    """F0-09: un borrado con confirm incorrecto no deja una entrada case.deleted engañosa."""
    c = make_case(analyst)
    n = len(find(audit_entries(admin, case_id=c["id"]), "case.deleted"))
    assert analyst.api.delete(f"/api/cases/{c['id']}", params={"confirm": "no"}).status_code == 400
    assert len(find(audit_entries(admin, case_id=c["id"]), "case.deleted")) == n


def test_actor_cannot_be_spoofed(admin, analyst, make_case):
    """F0-10: el actor sale de la sesión; ni el cuerpo ni cabeceras lo sustituyen."""
    r = analyst.api.post(
        "/api/cases",
        json=case_payload(actor="admin", actor_kind="system"),
        headers={"X-Actor": "admin", "X-Forwarded-User": "admin", "X-Remote-User": "admin"},
    )
    assert r.status_code in (201, 422)
    if r.status_code == 201:
        cid = r.json()["id"]
        es = find(audit_entries(admin, case_id=cid), "case.created")
        assert es and all(e["actor"] == analyst.username and e["actor_kind"] == "user" for e in es)
        analyst.api.delete(f"/api/cases/{cid}", params={"confirm": r.json()["name"]})


def test_member_and_graph_actions_audited(admin, analyst, analyst2, make_case):
    """F0-10: miembros y grafos dejan rastro con el caso."""
    c = make_case(analyst)
    add_member(analyst.api, c["id"], analyst2.id, "editor")
    g = analyst.api.post(f"/api/cases/{c['id']}/graphs", json={"name": "A"}).json()
    analyst.api.patch(f"/api/graphs/{g['id']}", json={"name": "B"})
    analyst.api.delete(f"/api/graphs/{g['id']}")
    analyst.api.delete(f"/api/cases/{c['id']}/members/{analyst2.id}")
    actions = {e["action"] for e in audit_entries(admin, case_id=c["id"])}
    assert {
        "case.created",
        "case.member_set",
        "graph.created",
        "graph.renamed",
        "graph.deleted",
        "case.member_removed",
    } <= actions


def test_denied_attempts_do_not_write_forged_entries(admin, analyst2, analyst, make_case):
    """F0-10: un intento rechazado (404) sobre un caso ajeno no crea case.updated/deleted para ese caso."""
    c = make_case(analyst)
    analyst2.api.patch(f"/api/cases/{c['id']}", json={"name": "pwned"})
    analyst2.api.delete(f"/api/cases/{c['id']}", params={"confirm": c["name"]})
    acts = [e["action"] for e in audit_entries(admin, case_id=c["id"])]
    assert "case.updated" not in acts and "case.deleted" not in acts


def test_user_and_role_changes_audited(admin, make_user):
    """F0-10: user.created y user.updated registran quién lo hizo."""
    u = make_user()
    assert admin.patch(f"/api/users/{u.id}", json={"role": "viewer"}).status_code == 200
    me = admin.get("/api/auth/me").json()["username"]
    es = audit_entries(admin)
    assert any(
        e["action"] == "user.created" and u.username in json.dumps(e) and e["actor"] == me
        for e in es
    )
    assert any(
        e["action"] == "user.updated" and u.username in json.dumps(e) and e["actor"] == me
        for e in es
    )
    assert u.password not in json.dumps(es)


def test_logout_password_and_mfa_audited(admin, make_user):
    """F0-10: auth.logout, auth.password_changed y auth.mfa_enabled quedan registrados sin secretos."""
    from helpers import enable_mfa, rand_password

    u = make_user()
    enable_mfa(u)
    new = rand_password()
    assert (
        u.api.post(
            "/api/auth/password", json={"current_password": u.password, "new_password": new}
        ).status_code
        == 204
    )
    r, api = login(u.username, new, totp=None)
    assert r.status_code == 401  # MFA activo: se pide el código
    assert u.api.post("/api/auth/logout").status_code == 204
    es = audit_entries(admin, actor=u.username)
    acts = {e["action"] for e in es}
    assert {"auth.mfa_enabled", "auth.password_changed", "auth.logout"} <= acts
    blob = json.dumps(audit_entries(admin))
    assert new not in blob and u.password not in blob and u.secret not in blob


def test_audit_query_params_validation(admin):
    """RNF-01: limit fuera de rango, tipos malos e inyección en filtros: 422 o resultado acotado, sin 500."""
    assert len(audit_entries(admin, limit=500)) <= 500
    r = admin.get("/api/audit", params={"limit": 501})
    assert r.status_code == 422 or len(r.json()) <= 500
    for lim in (0, -1, "abc", "1e9", 10**12):
        r = admin.get("/api/audit", params={"limit": lim})
        assert r.status_code in (200, 422), (lim, r.status_code)
        no_server_error(r)
        if r.status_code == 200:
            assert len(r.json()) <= 500
    for params in (
        {"actor": "x' OR '1'='1"},
        {"action": "'; DROP TABLE audit_log;--"},
        {"case_id": "no-uuid"},
        {"before_id": "abc"},
        {"before_id": -1},
        {"before_id": 10**30},
        {"case_id": "' OR 1=1--"},
    ):
        r = admin.get("/api/audit", params=params)
        assert r.status_code in (200, 404, 422), (params, r.status_code)
        no_server_error(r)
    assert audit_entries(admin, limit=1), "la auditoría desapareció"


def test_audit_ordering_pagination_and_shape(admin):
    """F0-10: del más reciente al más antiguo, before_id pagina sin solapes y la forma es la del contrato."""
    es = audit_entries(admin, limit=50)
    assert len(es) >= 2
    keys = {"id", "at", "actor", "actor_kind", "action", "case_id", "target", "details"}
    for e in es:
        assert keys <= set(e)
        datetime.fromisoformat(e["at"].replace("Z", "+00:00"))
    ids = [e["id"] for e in es]
    assert ids == sorted(ids, reverse=True) and len(set(ids)) == len(ids)
    older = audit_entries(admin, limit=10, before_id=ids[1])
    assert all(e["id"] < ids[1] for e in older)
    assert find(audit_entries(admin, action="auth.login"), "auth.logout") == []


def test_audit_filters_are_exact(admin, analyst, make_case):
    """F0-10: los filtros action/actor/case_id no devuelven entradas ajenas."""
    c = make_case(analyst)
    es = audit_entries(admin, case_id=c["id"])
    assert es and all(e["case_id"] == c["id"] for e in es)
    es = audit_entries(admin, action="case.created", actor=analyst.username)
    assert es and all(e["action"] == "case.created" and e["actor"] == analyst.username for e in es)
    assert audit_entries(admin, actor="nadie-" + rand_name()) == []
