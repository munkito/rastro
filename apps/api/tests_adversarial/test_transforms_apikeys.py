"""Claves de API de la organización y de usuario (F2-08, F2-14, RNF-09, RNF-10)."""

import json

import pytest
from helpers import Api, audit_entries, client, no_server_error, rand_name

ADMIN = "/api/admin/api-keys"
ME = "/api/me/api-keys"


@pytest.fixture(scope="module")
def src(admin):
    r = admin.get("/api/me/api-key-sources")
    assert r.status_code == 200, r.text
    srcs = r.json()
    if not srcs:
        pytest.skip("no hay fuentes que admitan clave")
    return srcs[0]


@pytest.fixture
def canary():
    return f"sk-canary-{rand_name('k')}-Zq9"


@pytest.fixture(autouse=True)
def _clean(admin, src, analyst, analyst2, viewer, auditor):
    """Deja sin claves de prueba la fuente (organización y usuarios) antes y después."""

    def wipe():
        admin.delete(f"{ADMIN}/{src}")
        for u in (analyst, analyst2, viewer, auditor, admin):
            u_api = u.api if hasattr(u, "api") else u
            u_api.delete(f"{ME}/{src}")

    wipe()
    yield
    wipe()


def everything(admin, canary_value):
    """Todo el texto que la API puede devolver al admin y que no debe contener el secreto."""
    parts = [admin.get(ADMIN).text, admin.get(ME).text, admin.get("/api/me/api-key-sources").text]
    parts.append(json.dumps(audit_entries(admin, limit=500)))
    parts.append(admin.get("/api/admin/transforms").text)
    m = client().get("/metrics")
    parts.append(m.text if m.status_code == 200 else "")
    return "\n".join(parts)


def put_org(admin, src, secret, **kw):
    return admin.put(ADMIN, json={"source_id": src, "secret": secret, **kw})


def test_secret_never_returned_anywhere(admin, src, canary):
    """F2-14 / RNF-09: el secreto de una clave de organización no vuelve en ninguna respuesta ni en la auditoría."""
    r = put_org(admin, src, canary)
    assert r.status_code == 200, r.text
    assert canary not in r.text and canary[-6:] not in r.text
    assert canary not in everything(admin, canary)
    assert canary[-8:] not in everything(admin, canary)


def test_user_secret_never_returned_anywhere(admin, analyst, src, canary):
    """F2-14 / RNF-09: lo mismo para la clave de un usuario, también al admin."""
    r = analyst.api.put(ME, json={"source_id": src, "secret": canary})
    assert r.status_code == 200, r.text
    assert canary not in r.text
    assert canary not in analyst.api.get(ME).text
    assert canary not in everything(admin, canary)


def test_list_entries_have_exactly_the_documented_fields(admin, src, canary):
    """F2-14: cada clave lista id, source_id, owner, scope, cuotas y fechas, sin ciphertext ni secreto."""
    put_org(admin, src, canary, daily_quota=5, monthly_quota=50)
    e = next(k for k in admin.get(ADMIN).json() if k["source_id"] == src)
    assert {
        "id",
        "source_id",
        "owner",
        "scope",
        "daily_quota",
        "monthly_quota",
        "created_at",
        "updated_at",
    } <= set(e)
    assert e["scope"] == "org" and e["owner"] is None
    assert (e["daily_quota"], e["monthly_quota"]) == (5, 50)
    banned = {"secret", "ciphertext", "nonce", "value", "key", "token"}
    assert not banned & set(e), set(e)


def test_replace_keeps_a_single_org_key_per_source(admin, src, canary):
    """F2-14 / F2-08: volver a hacer PUT sustituye la clave (una por fuente y dueño)."""
    put_org(admin, src, canary)
    put_org(admin, src, canary + "-2", daily_quota=7)
    mine = [k for k in admin.get(ADMIN).json() if k["source_id"] == src and k["scope"] == "org"]
    assert len(mine) == 1 and mine[0]["daily_quota"] == 7


@pytest.mark.parametrize("secret", ["", None, 123, True, [], {}, ["a"], {"a": "b"}])
def test_empty_or_non_string_secret_is_422(admin, src, secret):
    """F2-14: secreto vacío o que no es texto es 422 y no se guarda nada."""
    r = put_org(admin, src, secret)
    no_server_error(r)
    assert r.status_code == 422, r.text
    assert not [k for k in admin.get(ADMIN).json() if k["source_id"] == src]


def test_missing_secret_field_is_422(admin, src):
    """F2-14: sin campo `secret` la petición es 422."""
    r = admin.put(ADMIN, json={"source_id": src})
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("secret", ["a\x00b", "a\nb", "a\rb", "a\tb", "\x1b[31m", "x\x00"])
def test_control_characters_are_422(admin, src, secret):
    """F2-14: caracteres de control en el secreto son 422."""
    r = put_org(admin, src, secret)
    no_server_error(r)
    assert r.status_code == 422, r.text


def test_secret_length_boundary(admin, src):
    """F2-14: 4096 caracteres valen, 4097 son 422."""
    assert put_org(admin, src, "k" * 4096).status_code == 200
    r = put_org(admin, src, "k" * 4097)
    assert r.status_code == 422, r.text
    assert put_org(admin, src, "k" * 100_000).status_code in (413, 422)


def test_unicode_secret_is_accepted_and_not_leaked(admin, src):
    """F2-14: un secreto con unicode (ñ, kanji, emoji) es válido y no vuelve en claro."""
    sec = "clave-ñandú-日本語-🔑-Ωmega"
    r = put_org(admin, src, sec)
    assert r.status_code == 200, r.text
    assert "ñandú" not in everything(admin, sec) and "日本語" not in everything(admin, sec)


def test_unicode_secret_counted_in_characters(admin, src):
    """F2-14: el límite de 4096 es en caracteres, no en bytes (4096 «ñ» valen)."""
    assert put_org(admin, src, "ñ" * 4096).status_code == 200


@pytest.mark.parametrize(
    "bad",
    [
        "",
        " ",
        "nope",
        "x" * 5000,
        "ñandú",
        "../etc/passwd",
        "a/b",
        "' OR 1=1 --",
        None,
        5,
        [],
        {},
        True,
    ],
)
def test_unknown_or_invalid_source_is_422(admin, bad, canary):
    """F2-14: una fuente inexistente o de tipo erróneo es 422 y el secreto no se eco en la respuesta."""
    r = admin.put(ADMIN, json={"source_id": bad, "secret": canary})
    no_server_error(r)
    assert r.status_code == 422, r.text
    assert canary not in r.text
    if bad == "nope":
        assert r.json()["detail"] == "unknown_source"


def test_missing_source_does_not_echo_body_with_secret(admin, canary):
    """F2-14 / RNF-09: el 422 por campo ausente no devuelve el cuerpo (con el secreto) en `input`."""
    r = admin.put(ADMIN, json={"secret": canary})
    assert r.status_code == 422
    assert canary not in r.text


def test_wrong_type_secret_is_not_echoed(admin, src):
    """F2-14 / RNF-09: un 422 por tipo erróneo no devuelve el valor recibido."""
    r = admin.put(ADMIN, json={"source_id": src, "secret": {"inner": "sk-canary-echo"}})
    assert r.status_code == 422
    assert "sk-canary-echo" not in r.text


@pytest.mark.parametrize("field", ["daily_quota", "monthly_quota"])
@pytest.mark.parametrize("bad", [-1, -(10**9), 1.5, "x", [5], {}, 10**30])
def test_invalid_quotas_are_422(admin, src, field, bad):
    """F2-07 / F2-14: cuotas negativas, no enteras o de tipo erróneo son 422 y no guardan la clave."""
    r = admin.put(ADMIN, json={"source_id": src, "secret": "abc", field: bad})
    no_server_error(r)
    assert r.status_code == 422, r.text
    assert not [k for k in admin.get(ADMIN).json() if k["source_id"] == src]


def test_valid_and_null_quotas(admin, src):
    """F2-07: cuotas enteras positivas y null (sin límite) se aceptan."""
    assert put_org(admin, src, "abc", daily_quota=1, monthly_quota=1_000_000).status_code == 200
    assert put_org(admin, src, "abc", daily_quota=None, monthly_quota=None).status_code == 200
    e = next(k for k in admin.get(ADMIN).json() if k["source_id"] == src)
    assert e["daily_quota"] is None and e["monthly_quota"] is None


def test_extra_fields_cannot_make_org_key_a_user_key(admin, analyst, src):
    """RNF-01 (mass assignment): `owner`/`owner_user_id`/`scope` en el PUT de admin no cambian el dueño."""
    r = admin.put(
        ADMIN,
        json={
            "source_id": src,
            "secret": "abc",
            "owner": analyst.username,
            "owner_user_id": analyst.id,
            "scope": "user",
        },
    )
    no_server_error(r)
    if r.status_code == 200:
        keys = [k for k in admin.get(ADMIN).json() if k["source_id"] == src]
        assert all(k["scope"] == "org" and k["owner"] is None for k in keys), keys


def test_delete_missing_key_404_and_double_delete(admin, src):
    """F2-14: borrar una clave inexistente es 404; borrar dos veces, 204 y luego 404."""
    assert admin.delete(f"{ADMIN}/{src}").status_code == 404
    put_org(admin, src, "abc")
    assert admin.delete(f"{ADMIN}/{src}").status_code == 204
    assert admin.delete(f"{ADMIN}/{src}").status_code == 404


@pytest.mark.parametrize("bad", ["nope", "ñ", "x" * 3000, "%00", "a%00b"])
def test_delete_weird_source_is_404_or_422(admin, bad):
    """RNF-01: borrar fuentes raras no da 5xx."""
    r = admin.delete(f"{ADMIN}/{bad}")
    no_server_error(r)
    assert r.status_code in (404, 422)


def test_set_and_delete_are_audited_without_secret(admin, src, canary):
    """F2-14: api_key.set y api_key.deleted quedan en auditoría con la fuente y sin secreto."""
    put_org(admin, src, canary)
    admin.delete(f"{ADMIN}/{src}")
    for action in ("api_key.set", "api_key.deleted"):
        mine = [e for e in audit_entries(admin, action=action) if src in json.dumps(e)]
        assert mine, action
        assert canary not in json.dumps(mine)
        assert mine[0]["actor"] == "admin" or mine[0]["actor_kind"] == "user"


def test_rejected_secret_is_not_in_audit(admin, src):
    """RNF-09: un secreto rechazado por validación tampoco aparece en la auditoría."""
    bad = "sk-canary-rejected\x00zz"
    put_org(admin, src, bad)
    assert "sk-canary-rejected" not in json.dumps(audit_entries(admin, limit=500))


# --- /api/me/api-keys: aislamiento por usuario ---


def test_me_keys_need_session_and_csrf(src, analyst):
    """F2-14: /api/me/* exige sesión (401) y CSRF en escrituras (403)."""
    assert Api().get(ME).status_code == 401
    assert Api().put(ME, json={"source_id": src, "secret": "a"}).status_code == 401
    assert Api().delete(f"{ME}/{src}").status_code == 401
    assert Api().get("/api/me/api-key-sources").status_code == 401
    assert (
        analyst.api.put(ME, json={"source_id": src, "secret": "a"}, csrf=False).status_code == 403
    )


@pytest.mark.parametrize("who", ["analyst", "viewer", "auditor"])
def test_any_logged_in_user_manages_own_keys(request, who, src):
    """F2-14: cualquier rol con sesión gestiona sus propias claves."""
    u = request.getfixturevalue(who)
    assert u.api.put(ME, json={"source_id": src, "secret": "mi-clave"}).status_code == 200
    mine = [k for k in u.api.get(ME).json() if k["source_id"] == src]
    assert len(mine) == 1 and mine[0]["scope"] == "user"
    assert u.api.delete(f"{ME}/{src}").status_code == 204


def test_user_keys_are_isolated_between_users(analyst, analyst2, src, canary):
    """F2-14 (IDOR): un usuario no ve ni borra la clave de otro."""
    assert analyst.api.put(ME, json={"source_id": src, "secret": canary}).status_code == 200
    assert [k for k in analyst2.api.get(ME).json() if k["source_id"] == src] == []
    assert analyst2.api.delete(f"{ME}/{src}").status_code == 404
    assert len([k for k in analyst.api.get(ME).json() if k["source_id"] == src]) == 1
    assert analyst2.api.put(ME, json={"source_id": src, "secret": canary + "b"}).status_code == 200
    assert len([k for k in analyst.api.get(ME).json() if k["source_id"] == src]) == 1


def test_user_never_sees_org_keys_in_me_list(admin, analyst, src):
    """F2-14: /api/me/api-keys no lista la clave de la organización."""
    put_org(admin, src, "org-secret-xx")
    assert [k for k in analyst.api.get(ME).json() if k["source_id"] == src] == []
    assert analyst.api.delete(f"{ME}/{src}").status_code == 404
    assert [k for k in admin.get(ADMIN).json() if k["source_id"] == src and k["scope"] == "org"]


def test_user_delete_leaves_org_key_alone(admin, analyst, src):
    """F2-14: borrar la propia clave no toca la de la organización con la misma fuente."""
    put_org(admin, src, "org-secret-xx")
    analyst.api.put(ME, json={"source_id": src, "secret": "mi-clave"})
    assert analyst.api.delete(f"{ME}/{src}").status_code == 204
    assert [k for k in admin.get(ADMIN).json() if k["source_id"] == src and k["scope"] == "org"]


def test_admin_list_shows_user_key_with_owner_name_only(admin, analyst, src, canary):
    """F2-14: el admin ve las claves de usuario con `owner` = nombre de usuario (no su id) y scope user."""
    analyst.api.put(ME, json={"source_id": src, "secret": canary})
    k = next(k for k in admin.get(ADMIN).json() if k["source_id"] == src and k["scope"] == "user")
    assert k["owner"] == analyst.username
    assert canary not in json.dumps(k)


def test_user_cannot_set_own_quota_through_me(analyst, src):
    """RNF-01 (mass assignment): daily_quota/monthly_quota no se aceptan por /api/me (422 o se ignoran)."""
    r = analyst.api.put(
        ME, json={"source_id": src, "secret": "abc", "daily_quota": 5, "monthly_quota": 5}
    )
    no_server_error(r)
    assert r.status_code in (200, 422)
    if r.status_code == 200:
        k = next(k for k in analyst.api.get(ME).json() if k["source_id"] == src)
        assert k["daily_quota"] is None and k["monthly_quota"] is None


def test_user_cannot_pose_as_another_owner(analyst, analyst2, src):
    """RNF-01: owner/owner_user_id en /api/me no atan la clave a otra persona."""
    r = analyst.api.put(
        ME,
        json={
            "source_id": src,
            "secret": "abc",
            "owner": analyst2.username,
            "owner_user_id": analyst2.id,
        },
    )
    no_server_error(r)
    assert [k for k in analyst2.api.get(ME).json() if k["source_id"] == src] == []


@pytest.mark.parametrize("secret", ["", "a\x00", "k" * 4097, None, 7])
def test_me_secret_validation_matches_admin(analyst, src, secret):
    """F2-14: el PUT de usuario valida el secreto igual que el de admin."""
    r = analyst.api.put(ME, json={"source_id": src, "secret": secret})
    no_server_error(r)
    assert r.status_code == 422, r.text


def test_me_unknown_source_is_422(analyst, canary):
    """F2-14: fuente inexistente en /api/me es 422 sin eco del secreto."""
    r = analyst.api.put(ME, json={"source_id": "nope", "secret": canary})
    assert r.status_code == 422 and canary not in r.text


def test_sources_list_is_stable_strings(analyst):
    """F2-14: GET /api/me/api-key-sources devuelve una lista de identificadores de texto sin duplicados."""
    s = analyst.api.get("/api/me/api-key-sources").json()
    assert isinstance(s, list) and all(isinstance(x, str) and x for x in s)
    assert len(s) == len(set(s))


def test_user_key_audited_without_secret(admin, analyst, src, canary):
    """F2-14: la clave de usuario se audita (sin secreto) con el usuario como actor."""
    analyst.api.put(ME, json={"source_id": src, "secret": canary})
    mine = [
        e for e in audit_entries(admin, actor=analyst.username) if e["action"].startswith("api_key")
    ]
    assert mine
    assert canary not in json.dumps(mine)


def test_concurrent_puts_leave_one_key(admin, src):
    """F2-08: 10 PUT simultáneos de la misma fuente no dan 5xx y dejan una sola clave (índice único)."""
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(10) as ex:
        rs = list(ex.map(lambda i: put_org(admin, src, f"sec-{i}"), range(10)))
    for r in rs:
        no_server_error(r)
    assert (
        len([k for k in admin.get(ADMIN).json() if k["source_id"] == src and k["scope"] == "org"])
        == 1
    )
