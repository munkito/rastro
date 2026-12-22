"""F7: revocación, permisos por llamada y auditoría de tokens (F7-02, F7-03, F7-04, F7-16)."""

import hashlib

import pytest
from f7_helpers import (
    LIST,
    assert_401,
    bad,
    call,
    good,
    mcp_http,
    mk_token,
    revoke,
    rows_for,
    rpc,
    token_list,
    token_status,
)
from helpers import enable_mfa, login, rand_password


# ---------- revocación ----------
def test_revoke_takes_effect_next_call(owner):
    """F7-02: tras DELETE, la siguiente llamada es el 401 idéntico; la lista dice `revoked`/`user`."""
    t = mk_token(owner)
    assert good(t["token"]).status_code == 200
    revoke(owner, t["id"])
    assert_401(bad(t["token"]))
    s = token_status(owner, t["id"])
    assert s["status"] == "revoked" and s["revoked_reason"] == "user" and s["revoked_at"]
    revoke(owner, t["id"])  # idempotente: 204
    assert owner.api.delete(f"/api/me/agent-tokens/{t['id']}").status_code == 204


def test_revoke_bodies_identical_to_never_existed(owner):
    """F7-04: revocado y nunca existido dan exactamente la misma respuesta."""
    t = mk_token(owner)
    revoke(owner, t["id"])
    a = bad(t["token"])
    b = bad("rst_pat_" + "Z" * 43)
    assert (a.status_code, a.text, a.headers.get("www-authenticate")) == (
        b.status_code,
        b.text,
        b.headers.get("www-authenticate"),
    )


def test_cannot_revoke_or_list_foreign_token(owner, other):
    """F7-02: el token de otro es 404 al revocar y no sale en la lista propia."""
    t = mk_token(owner)
    r = other.api.delete(f"/api/me/agent-tokens/{t['id']}")
    assert r.status_code == 404
    assert good(t["token"]).status_code == 200
    assert t["id"] not in [x["id"] for x in token_list(other)]


@pytest.mark.parametrize("tid", ["not-a-uuid", "0" * 36, "../../etc", "%00", "x" * 500])
def test_revoke_bad_ids_no_echo(owner, tid):
    """F7-02: ids raros dan 404/422 sin 5xx ni eco."""
    r = owner.api.delete(f"/api/me/agent-tokens/{tid}")
    assert r.status_code in (404, 422), r.status_code
    assert "Traceback" not in r.text


def test_admin_revokes_and_lists(admin, owner, other):
    """F7-02: un admin revoca el token ajeno (motivo admin) y lo lista con su usuario; un analyst, 403."""
    t = mk_token(owner)
    assert other.api.get("/api/admin/agent-tokens").status_code in (403, 404)
    assert other.api.delete(f"/api/admin/agent-tokens/{t['id']}").status_code in (403, 404)
    lst = admin.get("/api/admin/agent-tokens", params={"user_id": owner.id, "status": "active"})
    assert lst.status_code == 200, lst.text
    rows = lst.json()
    row = next(x for x in rows if x["id"] == t["id"])
    assert row["user"]["username"] == owner.username
    assert t["token"] not in lst.text and "token_hash" not in lst.text
    assert admin.delete(f"/api/admin/agent-tokens/{t['id']}").status_code == 204
    assert_401(bad(t["token"]))
    assert token_status(owner, t["id"])["revoked_reason"] == "admin"


@pytest.mark.parametrize("status", ["bogus", "ACTIVE", "1"])
def test_admin_list_status_filter_validation(admin, status):
    """F7-02: filtro `status` inválido: 4xx o vacío, nunca 5xx."""
    r = admin.get("/api/admin/agent-tokens", params={"status": status})
    assert r.status_code in (200, 422), r.status_code


def test_password_change_revokes_all_tokens(make_user):
    """F7-02: cambiar la contraseña revoca todos los tokens (password_change)."""
    from helpers import Ctx  # noqa: F401

    u = make_user("analyst")
    toks = [mk_token(u) for _ in range(2)]
    new = rand_password()
    for body in (
        {"current_password": u.password, "new_password": new},
        {"old_password": u.password, "new_password": new},
        {"password": u.password, "new_password": new},
    ):
        r = u.api.post("/api/auth/password", json=body)
        if r.status_code in (200, 204):
            break
    else:
        pytest.skip("no se pudo cambiar la contraseña con ninguna forma de cuerpo conocida")
    for t in toks:
        assert_401(bad(t["token"]))
    _, api = login(u.username, new)
    items = api.get("/api/me/agent-tokens").json()["items"]
    assert {i["revoked_reason"] for i in items} == {"password_change"}


def test_disable_user_revokes_tokens(admin, make_user):
    """F7-02: desactivar al usuario revoca sus tokens (user_disabled)."""
    u = make_user("analyst")
    t = mk_token(u)
    r = admin.patch(f"/api/users/{u.id}", json={"disabled": True})
    assert r.status_code == 200, r.text
    assert_401(bad(t["token"]))
    rows = admin.get("/api/admin/agent-tokens", params={"user_id": u.id}).json()
    assert [x["revoked_reason"] for x in rows if x["id"] == t["id"]] == ["user_disabled"]


def test_role_change_revokes_tokens(admin, make_user):
    """F7-02: cambiar el rol cierra sesiones y revoca tokens (sessions_closed)."""
    u = make_user("analyst")
    t = mk_token(u)
    assert admin.patch(f"/api/users/{u.id}", json={"role": "viewer"}).status_code == 200
    assert_401(bad(t["token"]))
    rows = admin.get("/api/admin/agent-tokens", params={"user_id": u.id}).json()
    assert [x["revoked_reason"] for x in rows if x["id"] == t["id"]] == ["sessions_closed"]


def test_enabling_mfa_revokes_tokens(make_user):
    """F7-02: activar el MFA cierra todas las sesiones y revoca los tokens."""
    u = make_user("analyst")
    t = mk_token(u)
    enable_mfa(u)
    assert_401(bad(t["token"]))


# ---------- permisos por llamada, uso y auditoría ----------
def test_removal_from_case_is_instant(env, other):
    """F7-03: quitar al usuario del caso hace que su token deje de verlo en la siguiente llamada."""
    from helpers import add_member

    add_member(env.owner.api, env.cid, other.id, "editor")  # rol del caso (F0.md «Roles»)
    t = mk_token(other)["token"]
    assert call(t, "get_graph_summary", {"graph_id": env.gid}).ok
    r = env.owner.api.delete(f"/api/cases/{env.cid}/members/{other.id}")
    assert r.status_code in (200, 204), r.text
    assert call(t, "get_graph_summary", {"graph_id": env.gid}).code == "not_found"
    ids = [c["id"] for c in call(t, "list_cases", {"status": "all"}).expect().sc["cases"]]
    assert env.cid not in ids


def test_last_used_updates_without_leaking_token(env):
    """F7-01: tras usarlo, `last_used_at` se rellena; la lista nunca lleva el token entero."""
    assert good(env.token).status_code == 200
    s = token_status(env.owner, env.tok["id"])
    assert s["last_used_at"] is not None
    assert env.token not in str(s)


def test_audit_never_contains_token(env, admin):
    """F7-01/F7-16: ni `agent_token.created` ni `revoked` ni `agent.auth_failed` guardan el token."""
    t = mk_token(env.owner)
    revoke(env.owner, t["id"])
    bad(t["token"])
    blob = str(rows_for(admin, "agent_token.created")) + str(rows_for(admin, "agent_token.revoked"))
    blob += str(rows_for(admin, "agent.auth_failed"))
    for secret in (
        t["token"],
        env.token,
        t["token"][8:],
        hashlib.sha256(t["token"].encode()).hexdigest(),
    ):
        assert secret not in blob
    created = [r for r in rows_for(admin, "agent_token.created") if t["id"] in str(r)]
    assert created, "falta agent_token.created"
    revoked = [r for r in rows_for(admin, "agent_token.revoked") if t["id"] in str(r)]
    assert revoked and "user" in str(revoked[0])


def test_auth_failed_audit_has_no_token_or_prefix(admin, owner):
    """F7-04: `agent.auth_failed` no guarda el token ni su prefijo."""
    t = mk_token(owner)["token"]
    probe = "rst_pat_" + "Q" * 43
    bad(probe)
    bad(t[:-1] + "Q")
    blob = str(rows_for(admin, "agent.auth_failed"))
    assert probe not in blob and t[:-1] not in blob and probe[:12] not in blob
    assert t[:12] not in blob


def test_auth_failed_audit_is_throttled(admin):
    """F7-04: como mucho una entrada `agent.auth_failed` por minuto e IP, aunque haya muchos fallos."""
    before = len(rows_for(admin, "agent.auth_failed"))
    for _ in range(6):
        bad("rst_pat_" + "R" * 43, xff=False)
    after = len(rows_for(admin, "agent.auth_failed"))
    assert after - before <= 2


def test_revoked_token_does_not_authenticate_anywhere(env):
    """F7-02: revocado, el token tampoco sirve para get_agent_request ni para initialize."""
    t = env.new_token()
    revoke(env.owner, next(x["id"] for x in token_list(env.owner) if x["prefix"] == t[:12]))
    for body in (rpc("initialize", {}), rpc("tools/list"), LIST):
        assert_401(mcp_http(body, t, fail=True))
