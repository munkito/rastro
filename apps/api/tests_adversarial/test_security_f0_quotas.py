"""Seguridad de F0 tras la auditoría (17/12/2026): sesiones, paginación y cuotas (F0-06, F4, F6, F9, F14)."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from helpers import Api, case_payload, enable_mfa, login, rand_name, rand_password


def alive(cookie) -> bool:
    return Api(cookie).get("/api/auth/me").status_code == 200


def open_sessions(u, n, pause=0.02):
    cookies = []
    for _ in range(n):
        r, api = login(u.username, u.password)
        assert r.status_code == 200, r.text
        cookies.append(api.cookie)
        time.sleep(pause)
    return cookies


# ---------- Sesiones ----------


def test_password_change_kills_all_other_sessions(make_user):
    """F0-06/F4: tras cambiar la contraseña mueren las 5 sesiones antiguas; solo vive la que cambió."""
    u = make_user()
    old = open_sessions(u, 5)
    new = rand_password()
    r = u.api.post("/api/auth/password", json={"current_password": u.password, "new_password": new})
    assert r.status_code == 204, r.text
    assert [alive(c) for c in old] == [False] * 5, "sobrevive alguna sesión antigua"
    cur = u.api.cookie
    assert u.api.get("/api/auth/me").status_code == 200, "la sesión actual debía conservarse"
    assert login(u.username, u.password)[0].status_code == 401
    r, api = login(u.username, new)
    assert r.status_code == 200 and alive(api.cookie)
    assert cur is not None


def test_old_session_stays_dead_after_new_logins(make_user):
    """F4: una sesión anterior al cambio de contraseña no revive porque se abran sesiones nuevas."""
    u = make_user()
    old = open_sessions(u, 1)[0]
    new = rand_password()
    assert (
        u.api.post(
            "/api/auth/password", json={"current_password": u.password, "new_password": new}
        ).status_code
        == 204
    )
    u.password = new
    open_sessions(u, 3)
    assert not alive(old)


def test_enabling_mfa_kills_other_sessions(make_user):
    """F0-06: activar el MFA invalida las demás sesiones del usuario."""
    u = make_user()
    old = open_sessions(u, 3)
    enable_mfa(u)
    assert [alive(c) for c in old] == [False] * 3
    assert u.api.get("/api/auth/me").status_code == 200


def test_max_20_sessions_oldest_evicted(make_user):
    """F0-06/F9: como mucho 20 sesiones: la 21 expulsa la más antigua y solo esa."""
    u = make_user(do_login=False)
    cookies = open_sessions(u, 21)
    assert not alive(cookies[0]), "la sesión más antigua sigue viva con 21 abiertas"
    assert all(alive(c) for c in cookies[1:]), "se cerró otra sesión además de la más antigua"
    more = open_sessions(u, 2)
    assert not alive(cookies[1]) and not alive(cookies[2])
    assert alive(cookies[3]) and all(alive(c) for c in more)


def test_parallel_logins_never_exceed_20_sessions(make_user):
    """F9: 30 logins simultáneos dejan como mucho 20 sesiones vivas."""
    u = make_user(do_login=False)

    def one(_):
        r, api = login(u.username, u.password)
        return api.cookie if r.status_code == 200 else None

    with ThreadPoolExecutor(15) as ex:
        cookies = [c for c in ex.map(one, range(30)) if c]
    assert len(cookies) >= 20
    assert sum(alive(c) for c in cookies) <= 20


def test_logout_session_cannot_be_reused(make_user):
    """F0-06: tras logout, la cookie vieja no vale."""
    u = make_user()
    cookie = u.api.cookie
    assert u.api.post("/api/auth/logout").status_code == 204
    assert not alive(cookie)


# ---------- Paginación ----------

BAD_LIMITS = [
    "0",
    "501",
    "-1",
    "abc",
    str(10**30),
    "",
    "1.5",
    "1e2",
    "0x10",
    " ",
    "NaN",
    "1;2",
    "%00",
    "٣",
]
BAD_OFFSETS = ["-1", "abc", "", "-0.5", str(-(10**30)), "1e2", "NaN"]


@pytest.fixture
def pager(make_user, make_case):
    """Usuario con 7 casos; el primero (más antiguo) tiene 7 grafos (Grafo 1 + 6)."""
    u = make_user("analyst")
    cases = [make_case(u) for _ in range(7)]
    cid = cases[0]["id"]
    for i in range(6):
        assert u.api.post(f"/api/cases/{cid}/graphs", json={"name": f"g-{i}"}).status_code == 201
    return u, cases


@pytest.mark.parametrize("bad", BAD_LIMITS)
def test_bad_limit_is_422_never_500(pager, bad):
    """Paginación: limit fuera de rango o no numérico da 422 en casos y grafos."""
    u, cases = pager
    for path in ("/api/cases", f"/api/cases/{cases[0]['id']}/graphs"):
        r = u.api.get(path, params={"limit": bad})
        assert r.status_code == 422, (path, bad, r.status_code, r.text[:200])
        assert "Traceback" not in r.text


@pytest.mark.parametrize("bad", BAD_OFFSETS)
def test_bad_offset_is_422_never_500(pager, bad):
    """Paginación: offset negativo o no numérico da 422."""
    u, cases = pager
    for path in ("/api/cases", f"/api/cases/{cases[0]['id']}/graphs"):
        r = u.api.get(path, params={"offset": bad})
        assert r.status_code == 422, (path, bad, r.status_code, r.text[:200])


def test_huge_offset_and_boundaries_are_not_500(pager):
    """Paginación: offset enorme da 422 o lista vacía (nunca 500); limit 1 y 500 son válidos."""
    u, cases = pager
    for path in ("/api/cases", f"/api/cases/{cases[0]['id']}/graphs"):
        r = u.api.get(path, params={"offset": 10**30})
        assert r.status_code in (200, 422), (path, r.status_code, r.text[:200])
        if r.status_code == 200:
            assert r.json() == []
        assert u.api.get(path, params={"limit": 1}).status_code == 200
        assert len(u.api.get(path, params={"limit": 500}).json()) <= 500
        assert u.api.get(path, params={"limit": 3, "offset": 9999}).json() == []
        assert len(u.api.get(path, params={"limit": 2}).json()) == 2


def test_cases_pagination_is_consistent_newest_first(pager):
    """Paginación: páginas de 3 suman exactamente la lista completa, sin duplicados, del más reciente al más antiguo."""
    u, cases = pager
    full = [c["id"] for c in u.api.get("/api/cases", params={"limit": 500}).json()]
    assert full == [c["id"] for c in reversed(cases)], "orden no es del más reciente al más antiguo"
    paged = []
    for off in (0, 3, 6):
        paged += [
            c["id"] for c in u.api.get("/api/cases", params={"limit": 3, "offset": off}).json()
        ]
    assert paged == full and len(set(paged)) == 7
    assert [c["id"] for c in u.api.get("/api/cases").json()] == full  # límite por defecto


def test_graphs_pagination_is_consistent_oldest_first(pager):
    """Paginación: grafos del más antiguo al más reciente, sin duplicados entre páginas."""
    u, cases = pager
    path = f"/api/cases/{cases[0]['id']}/graphs"
    full = u.api.get(path, params={"limit": 500}).json()
    assert len(full) == 7 and full[0]["name"] == "Grafo 1"
    assert [g["created_at"] for g in full] == sorted(g["created_at"] for g in full)
    paged = []
    for off in (0, 3, 6):
        paged += u.api.get(path, params={"limit": 3, "offset": off}).json()
    assert [g["id"] for g in paged] == [g["id"] for g in full]


def test_pagination_does_not_leak_other_users_cases(pager, make_user):
    """RBAC+paginación: un offset/limit grande no revela casos ajenos."""
    u, cases = pager
    other = make_user("analyst")
    assert other.api.get("/api/cases", params={"limit": 500}).json() == []
    mine = {c["id"] for c in cases}
    assert {c["id"] for c in u.api.get("/api/cases", params={"limit": 500}).json()} == mine


# ---------- Cuotas ----------


def test_graph_quota_100_per_case_with_concurrent_creation(make_user, make_case):
    """F14: 100 grafos por caso como máximo; 25 altas simultáneas cerca del límite no lo superan."""
    u = make_user("analyst")
    cid = make_case(u)["id"]
    path = f"/api/cases/{cid}/graphs"
    for i in range(94):  # con «Grafo 1» son 95
        assert u.api.post(path, json={"name": f"q-{i}"}).status_code == 201
    with ThreadPoolExecutor(25) as ex:
        codes = list(
            ex.map(lambda i: u.api.post(path, json={"name": f"par-{i}"}).status_code, range(25))
        )
    assert codes.count(201) == 5, f"se crearon {codes.count(201)} en vez de 5: {codes}"
    assert set(codes) <= {201, 409}, codes
    total = len(u.api.get(path, params={"limit": 500}).json())
    assert total == 100, f"el caso tiene {total} grafos"
    r = u.api.post(path, json={"name": "uno-mas"})
    assert r.status_code == 409 and r.json()["detail"] == "quota_exceeded", r.text
    # Con la cuota llena, borrar uno libera plaza.
    gid = u.api.get(path, params={"limit": 1}).json()[0]["id"]
    assert u.api.delete(f"/api/graphs/{gid}").status_code == 204
    assert u.api.post(path, json={"name": "tras-borrar"}).status_code == 201


def test_graph_quota_is_per_case(make_user, make_case):
    """F14: llenar un caso no impide crear grafos en otro."""
    u = make_user("analyst")
    a, b = make_case(u)["id"], make_case(u)["id"]
    for i in range(99):
        u.api.post(f"/api/cases/{a}/graphs", json={"name": f"x-{i}"})
    assert u.api.post(f"/api/cases/{a}/graphs", json={"name": "y"}).status_code == 409
    assert u.api.post(f"/api/cases/{b}/graphs", json={"name": "y"}).status_code == 201


def test_case_quota_1000_per_user_with_concurrent_creation(admin, make_user):
    """F6: 1.000 casos por usuario como mucho; 30 altas simultáneas en el límite no lo superan (~15 s; los casos quedan en la BD de pruebas)."""
    u = make_user("analyst")

    def create(_: int) -> int:
        return u.api.post("/api/cases", json=case_payload(name=rand_name("q"))).status_code

    with ThreadPoolExecutor(16) as ex:
        first = list(ex.map(create, range(985)))
        assert first.count(201) == 985, set(first)
        last = list(ex.map(create, range(30)))
    assert last.count(201) == 15, f"{last.count(201)} creados en la franja final: {last}"
    assert set(last) <= {201, 409}
    r = u.api.post("/api/cases", json=case_payload())
    assert r.status_code == 409 and r.json()["detail"] == "quota_exceeded"
    total, off = 0, 0
    while True:
        page = u.api.get("/api/cases", params={"limit": 500, "offset": off}).json()
        total += len(page)
        if len(page) < 500:
            break
        off += 500
    assert total == 1000, total
