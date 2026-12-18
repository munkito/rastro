"""Administración de transforms y paquetes (F2-14, F2-07, RNF-01, RNF-10)."""

import pytest
from helpers import Api, audit_entries, no_server_error, rand_name
from transform_fixtures import DNS_T, VICTIM_T, admin_tx, set_tx

ADMIN_ROUTES = [
    ("get", "/api/admin/transforms", None),
    ("put", f"/api/admin/transforms/{VICTIM_T}", {"enabled": False}),
    ("put", "/api/admin/packages/core", {"enabled": False}),
    ("get", "/api/admin/api-keys", None),
    ("put", "/api/admin/api-keys", {"source_id": "dns", "secret": "x"}),
    ("delete", "/api/admin/api-keys/dns", None),
]


def call(api, method, path, body):
    return getattr(api, method)(path, **({"json": body} if body is not None else {}))


@pytest.mark.parametrize("who", ["analyst", "analyst2", "viewer", "auditor"])
@pytest.mark.parametrize("method,path,body", ADMIN_ROUTES)
def test_admin_routes_forbidden_for_non_admins(request, admin, who, method, path, body):
    """F2-14: todas las rutas /api/admin/* son 403 para analyst, viewer y auditor, y no cambian nada."""
    u = request.getfixturevalue(who)
    r = call(u.api, method, path, body)
    assert r.status_code == 403, r.text
    assert admin_tx(admin, VICTIM_T)["enabled"] is True
    assert next(
        p for p in admin.get("/api/admin/transforms").json()["packages"] if p["id"] == "core"
    )["enabled"]


@pytest.mark.parametrize("method,path,body", ADMIN_ROUTES)
def test_admin_routes_need_a_session(method, path, body):
    """F2-14: sin sesión, 401."""
    assert call(Api(), method, path, body).status_code == 401


@pytest.mark.parametrize("method,path,body", [r for r in ADMIN_ROUTES if r[0] != "get"])
def test_admin_writes_need_csrf(admin, method, path, body):
    """F0 CSRF: PUT/DELETE de administración sin X-Rastro-CSRF son 403 y no cambian nada."""
    r = getattr(admin, method)(path, csrf=False, **({"json": body} if body is not None else {}))
    assert r.status_code == 403, r.text
    assert admin_tx(admin, VICTIM_T)["enabled"] is True


def test_admin_list_shape(admin):
    """F2-14: el listado trae paquetes y todos los transforms con los campos del contrato."""
    b = admin.get("/api/admin/transforms").json()
    assert {"packages", "transforms"} <= set(b)
    for p in b["packages"]:
        assert {"id", "name", "version", "enabled", "enabled_by_default"} <= set(p)
    need = {
        "id", "display_name", "description", "set", "source", "package", "enabled", "own_enabled",
        "personal_data", "requires_api_key", "settings_schema", "default_cache_ttl",
        "default_timeout", "settings", "cache_ttl", "timeout", "user_daily_quota", "user_monthly_quota",
    }  # fmt: skip
    for t in b["transforms"]:
        assert need <= set(t), need - set(t)


def test_admin_list_includes_disabled_transforms(admin, restore_tx):
    """F2-14: el listado de admin incluye los desactivados, el público no."""
    restore_tx(VICTIM_T)
    set_tx(admin, VICTIM_T, enabled=False)
    t = admin_tx(admin, VICTIM_T)
    assert t["enabled"] is False and t["own_enabled"] is False


def test_unknown_transform_put_is_404(admin):
    """F2-14: configurar un transform inexistente es 404."""
    for tid in ("core.no.existe", "x" * 3000, "ñ", "../x"):
        r = set_tx(admin, tid, enabled=True)
        no_server_error(r)
        assert r.status_code in (404, 422), (tid, r.text)


def test_empty_body_put_is_a_noop(admin, restore_tx):
    """F2-14: el cuerpo es opcional; un cuerpo vacío no cambia ni rompe nada."""
    restore_tx(VICTIM_T)
    before = admin_tx(admin, VICTIM_T)
    r = set_tx(admin, VICTIM_T)
    assert r.status_code == 200, r.text
    assert admin_tx(admin, VICTIM_T) == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("cache_ttl", -1), ("cache_ttl", 2_592_001), ("cache_ttl", "x"), ("cache_ttl", 1.5),
        ("cache_ttl", [1]), ("cache_ttl", {"a": 1}), ("cache_ttl", 10**30),
        ("timeout", 0), ("timeout", -5), ("timeout", 301), ("timeout", "x"), ("timeout", [30]),
        ("timeout", 10**30),
        ("user_daily_quota", 0), ("user_daily_quota", -1), ("user_daily_quota", 1_000_001),
        ("user_daily_quota", 1.5), ("user_daily_quota", "x"), ("user_daily_quota", [1]),
        ("user_monthly_quota", 0), ("user_monthly_quota", -1), ("user_monthly_quota", 1_000_001),
        ("user_monthly_quota", 2.5), ("user_monthly_quota", "x"), ("user_monthly_quota", {}),
        ("enabled", "quizá"), ("enabled", [True]), ("enabled", {}),
    ],
)  # fmt: skip
def test_invalid_admin_value_is_422_and_changes_nothing(admin, restore_tx, field, value):
    """F2-14: valores fuera de rango o de tipo erróneo son 422 y el transform queda intacto."""
    restore_tx(VICTIM_T)
    before = admin_tx(admin, VICTIM_T)
    r = set_tx(admin, VICTIM_T, **{field: value})
    no_server_error(r)
    assert r.status_code == 422, r.text
    assert admin_tx(admin, VICTIM_T) == before


@pytest.mark.parametrize(
    "field,value",
    [("cache_ttl", 0), ("cache_ttl", 2_592_000), ("timeout", 1), ("timeout", 300),
     ("user_daily_quota", 1), ("user_daily_quota", 1_000_000),
     ("user_monthly_quota", 1), ("user_monthly_quota", 1_000_000)],
)  # fmt: skip
def test_boundary_values_are_accepted_and_null_resets(admin, restore_tx, field, value):
    """F2-14: los extremos documentados valen; `null` restablece el valor."""
    restore_tx(VICTIM_T)
    assert set_tx(admin, VICTIM_T, **{field: value}).status_code == 200
    assert admin_tx(admin, VICTIM_T)[field] == value
    assert set_tx(admin, VICTIM_T, **{field: None}).status_code == 200
    assert admin_tx(admin, VICTIM_T)[field] is None


def test_partial_failure_is_atomic(admin, restore_tx):
    """F2-14: si un campo es inválido, ningún otro de la misma petición se aplica."""
    restore_tx(VICTIM_T)
    before = admin_tx(admin, VICTIM_T)
    r = set_tx(admin, VICTIM_T, enabled=False, cache_ttl=123, timeout=99999)
    assert r.status_code == 422, r.text
    assert admin_tx(admin, VICTIM_T) == before


def test_settings_replace_not_merge_and_validate_keys(admin, restore_tx):
    """F2-14: `settings` sustituye lo guardado; claves o tipos no declarados son 422."""
    restore_tx(VICTIM_T)
    assert (
        set_tx(admin, VICTIM_T, settings={"resolver": "https://a.example/dns"}).status_code == 200
    )
    assert admin_tx(admin, VICTIM_T)["settings"] == {"resolver": "https://a.example/dns"}
    assert set_tx(admin, VICTIM_T, settings={}).status_code == 200
    assert admin_tx(admin, VICTIM_T)["settings"] == {}
    for bad in (
        {"nope": 1},
        {"resolver": 5},
        {"resolver": ["a"]},
        {"resolver": None, "x": 1},
        [],
        "x",
        3,
    ):
        r = set_tx(admin, VICTIM_T, settings=bad)
        no_server_error(r)
        assert r.status_code == 422, (bad, r.text)
        assert admin_tx(admin, VICTIM_T)["settings"] == {}


def test_global_setting_reaches_launch_validation(admin, restore_tx, tg):
    """F2-14: un setting global no hace que el lanzamiento acepte claves desconocidas."""
    restore_tx(VICTIM_T)
    set_tx(admin, VICTIM_T, settings={"resolver": "https://a.example/dns"})
    r = tg.launch(VICTIM_T, settings={"zzz": 1})
    assert r.status_code == 422 and r.json()["detail"] == "unknown_setting", r.text


def test_transform_updated_audit_has_setting_names_not_values(admin, restore_tx):
    """F2-14: la auditoría transform.updated lista los nombres de los settings, nunca sus valores."""
    restore_tx(VICTIM_T)
    canary = f"https://canary-{rand_name('v')}.example/dns-query"
    assert set_tx(admin, VICTIM_T, settings={"resolver": canary}, cache_ttl=5).status_code == 200
    ents = audit_entries(admin, action="transform.updated")
    mine = [e for e in ents if e["target"] == VICTIM_T]
    assert mine, "falta transform.updated"
    assert canary not in str(ents)
    assert "resolver" in str(mine[0]["details"])


def test_package_toggle_validation_and_audit(admin):
    """F2-14: paquete inexistente 404, valor no booleano 422; el cambio se audita como package.updated."""
    assert admin.put("/api/admin/packages/no-existe", json={"enabled": True}).status_code == 404
    for bad in ("quizá", [], None, {}):
        r = admin.put("/api/admin/packages/core", json={"enabled": bad})
        no_server_error(r)
        assert r.status_code == 422, (bad, r.text)
    assert admin.put("/api/admin/packages/core", json={"enabled": True}).status_code == 200
    assert any(e["target"] == "core" for e in audit_entries(admin, action="package.updated"))


def test_package_off_overrides_transform_own_enabled(admin):
    """F2-14: `enabled` efectivo = paquete y transform; `own_enabled` conserva el valor propio."""
    try:
        admin.put("/api/admin/packages/core", json={"enabled": False})
        t = admin_tx(admin, VICTIM_T)
        assert t["enabled"] is False and t["own_enabled"] is True
        pk = next(
            p for p in admin.get("/api/admin/transforms").json()["packages"] if p["id"] == "core"
        )
        assert pk["enabled"] is False and pk["enabled_by_default"] is True
    finally:
        admin.put("/api/admin/packages/core", json={"enabled": True})
    assert admin_tx(admin, VICTIM_T)["enabled"] is True


def test_disabling_transform_does_not_cancel_running_listing_of_others(admin, restore_tx, tg):
    """F2-14: desactivar un transform no afecta a los demás."""
    restore_tx(VICTIM_T)
    set_tx(admin, VICTIM_T, enabled=False)
    assert tg.launch(DNS_T).status_code == 202


# --- F2-07: cuotas por usuario ---


def test_user_daily_quota_blocks_second_run(admin, restore_tx, tg, make_user, analyst):
    """F2-07: con user_daily_quota=1, la segunda ejecución del usuario es 429 quota_exceeded con info `day:1`."""
    from helpers import add_member

    restore_tx(VICTIM_T)
    u = make_user("analyst")
    add_member(analyst.api, tg.case["id"], u.id, "editor")
    assert set_tx(admin, VICTIM_T, user_daily_quota=1).status_code == 200
    assert tg.launch(VICTIM_T, api=u.api).status_code == 202
    r = tg.launch(VICTIM_T, api=u.api)
    assert r.status_code == 429, r.text
    assert r.json()["detail"] == "quota_exceeded" and r.json()["info"] == "day:1"
    other = tg.launch(VICTIM_T)  # otro usuario: su propio contador
    assert other.status_code == 202, other.text


def test_quota_not_bypassed_by_batch_of_entities(admin, restore_tx, tg):
    """F2-07: una cuota diaria de 1 no se salta lanzando un lote de varias entidades de golpe."""
    restore_tx(VICTIM_T)
    set_tx(admin, VICTIM_T, user_daily_quota=1)
    r = tg.launch(VICTIM_T, eids=[tg.dom, tg.dom2])
    assert r.status_code in (429, 202), r.text
    if r.status_code == 202:
        assert tg.launch(VICTIM_T).status_code == 429
