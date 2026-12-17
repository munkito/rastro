"""Concurrencia: carreras en altas, borrados, logins y TOTP (F0-04, F0-05, F0-07, F0-09)."""

import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from helpers import (
    Api,
    add_member,
    case_payload,
    fresh_code,
    login,
    rand_name,
    rand_password,
)


def race(n, fn):
    """Lanza n llamadas a fn(i) a la vez (barrera) y devuelve la lista de respuestas."""
    barrier = threading.Barrier(n)

    def run(i):
        barrier.wait()
        return fn(i)

    with ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(run, range(n)))


def test_20_concurrent_creations_same_username_exactly_one_201(admin):
    """F0-04: 20 altas simultáneas del mismo username: exactamente una 201, el resto 409, ningún 500."""
    name = rand_name("race")
    pw = rand_password()
    rs = race(
        20,
        lambda i: admin.post(
            "/api/users", json={"username": name, "password": pw, "role": "viewer"}
        ),
    )
    codes = Counter(r.status_code for r in rs)
    assert codes[201] == 1, codes
    assert codes[409] == 19, codes
    assert all(r.json()["detail"] == "username_taken" for r in rs if r.status_code == 409)
    assert len([u for u in admin.get("/api/users").json() if u["username"] == name]) == 1


def test_concurrent_removal_of_two_owners_leaves_one(admin, analyst, analyst2, make_case):
    """F0-07: dos borrados simultáneos de los dos únicos owners: uno 204, otro 409 last_owner; queda un owner."""
    c = make_case(analyst)
    cid = c["id"]
    add_member(analyst.api, cid, analyst2.id, "owner")
    targets = [analyst.id, analyst2.id]
    rs = race(2, lambda i: admin.delete(f"/api/cases/{cid}/members/{targets[i]}"))
    codes = sorted(r.status_code for r in rs)
    assert codes == [204, 409], codes
    owners = [m for m in admin.get(f"/api/cases/{cid}/members").json() if m["role"] == "owner"]
    assert len(owners) == 1, "el caso se quedó sin owner por una carrera"


def test_many_concurrent_owner_removals_never_empty_the_case(admin, make_user, make_case):
    """F0-07: 6 owners, 6 borrados a la vez: como máximo 5 tienen éxito y al menos 1 owner sobrevive."""
    owners = [make_user("analyst") for _ in range(6)]
    c = make_case(owners[0])
    for o in owners[1:]:
        add_member(owners[0].api, c["id"], o.id, "owner")
    rs = race(6, lambda i: admin.delete(f"/api/cases/{c['id']}/members/{owners[i].id}"))
    assert Counter(r.status_code for r in rs)[204] <= 5
    assert all(r.status_code < 500 for r in rs)
    assert any(m["role"] == "owner" for m in admin.get(f"/api/cases/{c['id']}/members").json())


def test_concurrent_demotion_and_removal_of_last_two_owners(admin, analyst, analyst2, make_case):
    """F0-07: degradar a uno y quitar al otro a la vez no deja el caso sin owner."""
    c = make_case(analyst)
    cid = c["id"]
    add_member(analyst.api, cid, analyst2.id, "owner")
    fns = [
        lambda: admin.put(f"/api/cases/{cid}/members/{analyst.id}", json={"role": "viewer"}),
        lambda: admin.delete(f"/api/cases/{cid}/members/{analyst2.id}"),
    ]
    rs = race(2, lambda i: fns[i]())
    assert all(r.status_code < 500 for r in rs)
    assert any(m["role"] == "owner" for m in admin.get(f"/api/cases/{cid}/members").json())


def test_concurrent_logins_same_user_all_succeed_with_distinct_sessions(make_user):
    """F0-06: 15 logins simultáneos del mismo usuario: todos 200, cookies distintas y todas válidas."""
    u = make_user(do_login=False)
    rs = race(15, lambda i: login(u.username, u.password))
    assert all(r.status_code == 200 for r, _ in rs), Counter(r.status_code for r, _ in rs)
    cookies = [a.cookie for _, a in rs]
    assert len(set(cookies)) == 15
    assert all(Api(c).get("/api/auth/me").status_code == 200 for c in cookies)


def test_concurrent_logins_wrong_and_right_mixed(make_user):
    """F0-04: mezcla de logins buenos y malos a la vez: buenos 200, malos 401, ninguno 500."""
    u = make_user(do_login=False)
    rs = race(
        12,
        lambda i: login(u.username, u.password if i % 2 else "mala-contraseña-xx", skip_429=True),
    )
    for i, (r, _) in enumerate(rs):
        assert r.status_code == (200 if i % 2 else 401), (i, r.status_code)


def test_concurrent_case_creation_distinct_ids_one_graph_each(analyst, admin):
    """F0-08/F0-09: 12 altas de caso simultáneas: 12 ids distintos y cada caso con un único «Grafo 1»."""
    rs = race(12, lambda i: analyst.api.post("/api/cases", json=case_payload()))
    assert all(r.status_code == 201 for r in rs), Counter(r.status_code for r in rs)
    ids = [r.json()["id"] for r in rs]
    assert len(set(ids)) == 12
    try:
        for r in rs:
            assert [
                g["name"] for g in analyst.api.get(f"/api/cases/{r.json()['id']}/graphs").json()
            ] == ["Grafo 1"]
    finally:
        for r in rs:
            admin.delete(f"/api/cases/{r.json()['id']}", params={"confirm": r.json()["name"]})


def test_concurrent_delete_same_case_exactly_one_204(analyst, make_case):
    """F0-09: 8 borrados simultáneos del mismo caso: un 204 y el resto 404; sin 500."""
    c = make_case(analyst)
    rs = race(
        8, lambda i: analyst.api.delete(f"/api/cases/{c['id']}", params={"confirm": c["name"]})
    )
    codes = Counter(r.status_code for r in rs)
    assert codes[204] == 1 and codes[204] + codes[404] == 8, codes


def test_same_totp_used_concurrently_succeeds_once(mfa_user):
    """F0-05: el mismo código TOTP en 8 logins simultáneos: solo uno entra (carrera en el control de reutilización)."""
    code = fresh_code(mfa_user)
    rs = race(8, lambda i: login(mfa_user.username, mfa_user.password, totp=code))
    codes = Counter(r.status_code for r, _ in rs)
    assert codes[200] == 1, codes
    assert all(r.status_code in (200, 401, 429) for r, _ in rs)


def test_concurrent_case_updates_do_not_corrupt(analyst, make_case):
    """F0-08: 10 PATCH simultáneos con valores distintos: todos 200 y el resultado es uno de ellos (sin mezcla)."""
    c = make_case(analyst)
    names = [rand_name("n") for _ in range(10)]
    rs = race(
        10,
        lambda i: analyst.api.patch(
            f"/api/cases/{c['id']}", json={"name": names[i], "description": names[i]}
        ),
    )
    assert all(r.status_code == 200 for r in rs)
    got = analyst.api.get(f"/api/cases/{c['id']}").json()
    assert got["name"] == got["description"] and got["name"] in names
    c["name"] = got["name"]


def test_concurrent_password_changes_leave_one_working_password(make_user):
    """F0-04: dos cambios de contraseña simultáneos: sin 500 y exactamente una contraseña nueva funciona."""
    u = make_user()
    pws = [rand_password(), rand_password()]
    rs = race(
        2,
        lambda i: u.api.post(
            "/api/auth/password", json={"current_password": u.password, "new_password": pws[i]}
        ),
    )
    assert all(r.status_code < 500 for r in rs)
    working = [p for p in pws + [u.password] if login(u.username, p)[0].status_code == 200]
    assert len(working) == 1, working
