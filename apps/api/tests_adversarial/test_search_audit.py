"""F3b-02: cada búsqueda queda auditada (`search.global`) y el límite de 30/min por usuario."""

import secrets
from concurrent.futures import ThreadPoolExecutor

import pytest
from f3b_helpers import search, search_audit
from graph_helpers import G, ent
from helpers import Api, add_member, login, rand_ip


def tok():
    return "zq" + secrets.token_hex(5)


@pytest.fixture
def me(make_user, gcase, analyst):
    u = make_user("analyst")
    add_member(analyst.api, gcase["id"], u.id, "editor")
    return u


# ---- auditoría ----------------------------------------------------------------------------------


def n_cases(details):
    """`cases` puede ser un número o la lista de casos tocados (el contrato dice solo «cases»)."""
    c = details["cases"]
    return len(c) if isinstance(c, (list, tuple)) else c


def test_each_search_is_audited_with_details(g, me, admin, gcase):
    """F3b-02: `search.global` con details {q, results, cases}; también sin resultados."""
    t = tok()
    g.add(
        ent("a", "rastro.Phrase", f"auditado {t} 1"), ent("b", "rastro.Phrase", f"auditado {t} 2")
    )
    assert search(me.api, t).status_code == 200
    assert search(me.api, "jjjkkkwwwvvv").status_code == 200
    entries = search_audit(admin, me.username)
    assert len(entries) == 2
    by_q = {e["details"]["q"]: e for e in entries}
    hit = by_q[t]["details"]
    assert hit["results"] == 2 and n_cases(hit) == 1
    empty = [e for e in entries if e["details"]["results"] == 0]
    assert len(empty) == 1 and n_cases(empty[0]["details"]) == 0
    for e in entries:
        assert e["actor"] == me.username and e["action"] == "search.global"
        assert set(e["details"]) >= {"q", "results", "cases"}


def test_audit_counts_cases_touched(make_case, analyst, make_user, admin):
    """F3b-02: `cases` cuenta los casos distintos con resultados."""
    t = tok()
    u = make_user("analyst")
    for _ in range(3):
        c = make_case(analyst)
        r = analyst.api.post(f"/api/cases/{c['id']}/graphs", json={"name": "x"})
        G(analyst.api, c["id"], r.json()["id"]).add(ent("a", "rastro.Phrase", f"multi {t}"))
        add_member(analyst.api, c["id"], u.id, "viewer")
    assert search(u.api, t).status_code == 200
    d = search_audit(admin, u.username)[0]["details"]
    assert d["results"] == 3 and n_cases(d) == 3


def test_repeated_search_audited_each_time(g, me, admin):
    """F3b-02: la misma búsqueda repetida deja una entrada por petición."""
    t = tok()
    for _ in range(4):
        search(me.api, t)
    assert len(search_audit(admin, me.username)) == 4


def test_audit_q_is_recorded_for_long_and_unicode_q(me, admin):
    """F3b-02: q largo y unicode se audita sin romper (y se puede leer)."""
    q = "ñ😀" * 100
    assert search(me.api, q).status_code == 200
    e = search_audit(admin, me.username)
    assert len(e) == 1 and e[0]["details"]["q"].strip() == q.strip()


def test_audit_not_polluted_by_other_users(me, make_user, admin):
    """F3b-02: la auditoría atribuye cada búsqueda a su autor."""
    other = make_user("analyst")
    search(other.api, "abcdef")
    search(me.api, "ghijkl")
    assert [e["details"]["q"] for e in search_audit(admin, me.username)] == ["ghijkl"]
    assert [e["details"]["q"] for e in search_audit(admin, other.username)] == ["abcdef"]


def test_search_does_not_leak_results_into_audit(g, me, admin):
    """F3b-02/RNF-05: la auditoría guarda cuántos, no qué: sin valores de entidades en `details`."""
    t = tok()
    g.add(ent("a", "rastro.Phrase", f"secretillo {t} confidencial"))
    search(me.api, t)
    e = search_audit(admin, me.username)[0]
    assert "confidencial" not in str(e)


def test_audit_not_writable_by_search_user(me):
    """F0 auditoría: un analista no lee la auditoría de las búsquedas (403/404)."""
    r = me.api.get("/api/audit", params={"action": "search.global"})
    assert r.status_code in (403, 404)


def test_unauthenticated_not_audited(admin):
    """F3b-02: un 401 no deja entrada de auditoría de búsqueda."""
    before = len(search_audit(admin, "unknown"))
    search(Api(None), "abcdef")
    assert len(search_audit(admin, "unknown")) == before


# ---- límite de 30 por minuto y usuario (usuarios nuevos: no se contaminan entre sí) ---------------


def test_31st_request_is_429(me, admin):
    """F3b-02: 30 búsquedas por minuto; la 31.ª, 429 `rate_limited`, que no se audita."""
    codes = [search(me.api, f"consulta{i:02d}").status_code for i in range(31)]
    assert codes[:30] == [200] * 30, codes
    assert codes[30] == 429
    r = search(me.api, "otra-mas")
    assert r.status_code == 429 and "rate_limited" in r.text
    assert len(search_audit(admin, me.username)) == 30


def test_limit_is_per_user(me, make_user):
    """F3b-02: agotar el límite de un usuario no afecta a otro."""
    other = make_user("analyst")
    for i in range(31):
        search(me.api, f"consulta{i:02d}")
    assert search(me.api, "abcdef").status_code == 429
    assert search(other.api, "abcdef").status_code == 200


def test_limit_not_bypassed_by_xff_or_query_variants(me):
    """F3b-02: cambiar X-Forwarded-For, mayúsculas o espacios no da cupo nuevo."""
    for i in range(30):
        r = search(me.api, f"variante{i:02d}", headers={"X-Forwarded-For": rand_ip()})
        assert r.status_code == 200
    for q in ("VARIANTE00", "  variante00  ", "otracosa"):
        r = search(me.api, q, headers={"X-Forwarded-For": rand_ip()})
        assert r.status_code == 429, q


def test_limit_shared_across_sessions_of_same_user(me):
    """F3b-02: el cupo es del usuario, no de la sesión: dos sesiones comparten los 30."""
    r, second = login(me.username, me.password)
    assert r.status_code == 200
    for i in range(15):
        assert search(me.api, f"sesion{i:02d}").status_code == 200
        assert search(second, f"sesion{i:02d}b").status_code == 200
    assert search(second, "sesion-31").status_code == 429
    assert search(me.api, "sesion-32").status_code == 429


def test_limit_is_atomic_under_concurrency(me):
    """F3b-02: 45 peticiones simultáneas dan exactamente 30 respuestas 200 y 15 429."""
    with ThreadPoolExecutor(max_workers=15) as ex:
        codes = list(ex.map(lambda i: search(me.api, f"paralelo{i:02d}").status_code, range(45)))
    assert codes.count(200) == 30 and codes.count(429) == 15, sorted(set(codes))


def test_rejected_422_still_cannot_flood_unbounded(me):
    """F3b-02/RNF-01: 60 peticiones inválidas seguidas no dan 500 (422 o 429)."""
    codes = {search(me.api, "ab").status_code for _ in range(60)}
    assert codes <= {422, 429}, codes
