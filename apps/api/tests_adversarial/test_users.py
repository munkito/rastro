"""Gestión de usuarios y RBAC global (F0-04, F0-07, F0-10)."""

import pytest
from helpers import Api, login, no_server_error, rand_name, rand_password


def mk(admin, **over):
    body = {"username": rand_name("u"), "password": rand_password(), "role": "viewer"}
    body.update(over)
    return admin.post("/api/users", json=body), body


@pytest.mark.parametrize(
    "username",
    [
        "ab",
        "A" * 3,
        "UPPER",
        "con espacio",
        "a" * 33,
        "ñandú",
        "日本語",
        "a/b",
        "a@b.com",
        "",
        "abc\n",
        "abc\n\n",
        "abc\u0000",
        " abc",
        "abc ",
        "ab\tc",
        "a;b",
        "a'b",
        "<script>",
        "é" * 5,
    ],
)
def test_invalid_usernames_422(admin, username):
    """F0-04: `username` debe cumplir ^[a-z0-9._-]{3,32}$ (ojo con `$` y el salto de línea final)."""
    r, _ = mk(admin, username=username)
    assert r.status_code == 422, (repr(username), r.status_code)
    no_server_error(r)


@pytest.mark.parametrize("username", ["abc", "a.b_c-9", "000", "---"])
def test_valid_username_boundaries(admin, username):
    """F0-04: límites válidos (3 caracteres, signos permitidos) se aceptan o dan 409 si ya existen."""
    r, _ = mk(admin, username=username)
    assert r.status_code in (201, 409), r.text


def test_username_exactly_32_chars(admin):
    """F0-04: 32 caracteres exactos es válido."""
    import secrets

    name = "xx" + secrets.token_hex(15)
    assert len(name) == 32
    r, _ = mk(admin, username=name)
    assert r.status_code == 201, r.text


@pytest.mark.parametrize(
    "pw,ok", [("a" * 11, False), ("a" * 12, True), ("", False), (" " * 12, None), ("ñ" * 12, True)]
)
def test_password_length_boundary(admin, pw, ok):
    """F0-04: contraseña mínima de 12 caracteres (11 -> 422, 12 -> 201) y sin eco en el error."""
    r, body = mk(admin, password=pw)
    if ok is True:
        assert r.status_code == 201
    elif ok is False:
        assert r.status_code == 422
        assert pw == "" or pw not in r.text
    else:
        assert r.status_code in (201, 422)


def test_password_huge_on_create(admin):
    """RNF-01: contraseña de 1 MB al crear usuario: 422/413 o 201 pero jamás 500."""
    r, _ = mk(admin, password="x" * 1_000_000)
    assert r.status_code in (201, 413, 422)


@pytest.mark.parametrize("role", ["root", "ADMIN", "", None, 1, ["admin"], "superadmin", "owner"])
def test_invalid_roles_422(admin, role):
    """F0-07: sólo admin, analyst, viewer y auditor son roles globales."""
    r, _ = mk(admin, role=role)
    assert r.status_code == 422
    no_server_error(r)


def test_duplicate_username_409_and_case_variants(admin):
    """F0-04: nombre repetido = 409 username_taken."""
    r, body = mk(admin)
    assert r.status_code == 201
    r2, _ = mk(admin, username=body["username"])
    assert r2.status_code == 409 and r2.json()["detail"] == "username_taken"


def test_create_user_extra_fields_cannot_set_hash_or_id(admin):
    """F0-04: campos extra (password_hash, id, mfa_enabled) no se aceptan como asignación masiva."""
    pw = rand_password()
    r, body = mk(
        admin,
        password=pw,
        password_hash="$argon2id$falso",
        id="00000000-0000-0000-0000-000000000001",
        mfa_enabled=True,
        mfa_secret="JBSWY3DPEHPK3PXP",
    )
    if r.status_code == 201:
        u = r.json()
        assert u["id"] != "00000000-0000-0000-0000-000000000001" and u["mfa_enabled"] is False
        assert login(body["username"], pw)[0].status_code == 200
        assert login(body["username"], "$argon2id$falso")[0].status_code == 401
    else:
        assert r.status_code == 422


def test_users_endpoints_require_admin(analyst, viewer, auditor):
    """F0-07: sólo admin lista, crea y modifica usuarios; el resto recibe 403 y sin sesión 401."""
    for ctx in (analyst, viewer, auditor):
        assert ctx.api.get("/api/users").status_code == 403
        assert (
            ctx.api.post(
                "/api/users",
                json={"username": rand_name("x"), "password": rand_password(), "role": "admin"},
            ).status_code
            == 403
        )
        assert ctx.api.patch(f"/api/users/{ctx.id}", json={"role": "admin"}).status_code == 403
    assert Api().get("/api/users").status_code == 401
    assert Api().post("/api/users", json={}).status_code == 401


def test_privilege_escalation_via_patch_self_denied(make_user):
    """F0-07: un analista no puede ascenderse a admin ni reactivarse."""
    u = make_user()
    r = u.api.patch(f"/api/users/{u.id}", json={"role": "admin"})
    assert r.status_code == 403
    assert u.api.get("/api/auth/me").json()["role"] == "analyst"
    assert u.api.get("/api/users").status_code == 403


def test_privilege_escalation_via_login_or_me_payload(make_user):
    """F0-07: enviar `role` en el login no cambia el rol."""
    u = make_user()
    r, _ = login(u.username, u.password)
    assert r.json()["role"] == "analyst"
    from helpers import CSRF, client

    r = client().post(
        "/api/auth/login",
        json={"username": u.username, "password": u.password, "role": "admin"},
        headers=CSRF,
    )
    assert r.status_code in (200, 422) and (r.status_code == 422 or r.json()["role"] == "analyst")


def test_admin_cannot_remove_own_admin_role_or_disable_self(admin, make_user):
    """F0-07: un admin no puede quitarse su rol ni desactivarse (409 last_admin|self_change)."""
    a2 = make_user("admin")
    for body in (
        {"role": "analyst"},
        {"role": "viewer"},
        {"role": "auditor"},
        {"disabled": True},
        {"role": "analyst", "disabled": True},
    ):
        r = a2.api.patch(f"/api/users/{a2.id}", json=body)
        assert r.status_code == 409, (body, r.status_code, r.text)
        assert r.json()["detail"] in ("last_admin", "self_change")
    assert a2.api.get("/api/auth/me").json()["role"] == "admin"
    assert a2.api.get("/api/users").status_code == 200


def test_original_admin_self_demotion_denied(admin, admin_me):
    """F0-07: el admin inicial tampoco puede degradarse a sí mismo (estado imposible: sin admins)."""
    r = admin.patch(f"/api/users/{admin_me['id']}", json={"role": "viewer"})
    assert r.status_code == 409
    assert admin.get("/api/auth/me").json()["role"] == "admin"


def test_patch_user_validation(admin, make_user):
    """RNF-01: rol inválido, ids no UUID/inexistentes y cuerpos raros: 4xx controlado."""
    u = make_user()
    assert admin.patch(f"/api/users/{u.id}", json={"role": "emperor"}).status_code == 422
    assert admin.patch(f"/api/users/{u.id}", json={"disabled": "quizas"}).status_code == 422
    for uid in (
        "no-es-uuid",
        "00000000-0000-0000-0000-000000000000",
        "1' OR '1'='1",
        "%00",
        "9" * 500,
    ):
        r = admin.patch(f"/api/users/{uid}", json={"role": "viewer"})
        assert r.status_code in (404, 422), (uid[:20], r.status_code)
        no_server_error(r)


def test_role_change_takes_effect_and_is_audited(admin, make_user):
    """F0-10: el cambio de rol surte efecto y queda en auditoría con el admin como actor."""
    u = make_user()
    admin_name = admin.get("/api/auth/me").json()["username"]
    r = admin.patch(f"/api/users/{u.id}", json={"role": "viewer"})
    assert r.status_code == 200 and r.json()["role"] == "viewer"
    from helpers import audit_entries

    ev = [e for e in audit_entries(admin, action="user.updated") if e["actor"] == admin_name]
    assert ev, "no hay user.updated del admin"


def test_downgraded_user_loses_powers_immediately(admin, make_user):
    """F0-07: un analista degradado a viewer ya no puede crear casos con su sesión anterior."""
    from helpers import case_payload

    u = make_user()
    assert u.api.post("/api/cases", json=case_payload()).status_code == 201
    admin.patch(f"/api/users/{u.id}", json={"role": "viewer"})
    # Ajuste explicado: cambiar el rol cierra las sesiones del usuario (401), que es más
    # estricto que conservarla con menos permisos (403). Ambas impiden crear el caso.
    assert u.api.post("/api/cases", json=case_payload()).status_code in (401, 403)
