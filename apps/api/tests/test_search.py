"""F3b/B3: búsqueda global (permisos entre casos, comodines, auditoría y límite de peticiones)."""

import asyncio
from typing import Any

import pytest

from tests.conftest import Client, MakeClient, case_body
from tests.graph_api_helpers import op, post_ok

LOC = "rastro.Location"


async def seed(
    c: Client, case_name: str, values: list[str], type_id: str = LOC, **extra: Any
) -> tuple[str, str]:
    """Crea un caso con un grafo y las entidades dadas; devuelve (case_id, graph_id)."""
    r = await c.post("/api/cases", json=case_body(name=case_name))
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    gid = (await c.get(f"/api/cases/{cid}/graphs")).json()[0]["id"]
    ents = [
        {"tmp_id": f"t{i}", "type_id": type_id, "value": v, **extra} for i, v in enumerate(values)
    ]
    await post_ok(c, gid, 0, op("add_entities", {"entities": ents}))
    return cid, gid


async def search(c: Client, q: str) -> Any:
    return await c.get("/api/search", params={"q": q})


async def values(c: Client, q: str) -> list[str]:
    r = await search(c, q)
    assert r.status_code == 200, r.text
    return [h["value"] for h in r.json()["results"]]


async def test_basic_hit_shape(make_user: MakeClient) -> None:
    c = await make_user("ana")
    cid, gid = await seed(c, "Caso A", ["Calle Mayor 1", "Plaza Mayor 5", "Otra cosa"])
    r = await search(c, "  mayor ")
    body = r.json()
    assert r.status_code == 200 and body["truncated"] is False
    assert sorted(h["value"] for h in body["results"]) == ["Calle Mayor 1", "Plaza Mayor 5"]
    hit = body["results"][0]
    assert hit["case_id"] == cid and hit["case_name"] == "Caso A" and hit["graph_id"] == gid
    assert hit["type_id"] == LOC and hit["graph_name"] and hit["entity_id"]
    assert 0 <= hit["score"] <= 1
    scores = [h["score"] for h in body["results"]]
    assert scores == sorted(scores, reverse=True)


async def test_match_in_properties_and_fuzzy(make_user: MakeClient) -> None:
    c = await make_user("ana")
    await seed(c, "Caso A", ["Sede"], properties={"city": "Zaragoza"})
    assert await values(c, "zarago") == ["Sede"]  # ILIKE en propiedades
    await seed(c, "Caso B", ["Calle Mayor 1"])
    assert await values(c, "calle mayro 1") == ["Calle Mayor 1"]  # pg_trgm tolera erratas


async def test_other_users_cases_are_invisible(make_user: MakeClient) -> None:
    a = await make_user("ana")
    b = await make_user("beto")
    await seed(a, "Caso A", ["secreto-alfa"])
    await seed(b, "Caso B", ["secreto-beta"])
    assert await values(a, "secreto") == ["secreto-alfa"]
    assert await values(b, "secreto") == ["secreto-beta"]


async def test_closed_and_archived_cases_are_excluded(make_user: MakeClient) -> None:
    c = await make_user("ana")
    cid, _ = await seed(c, "Caso A", ["marcador-uno"])
    assert await values(c, "marcador") == ["marcador-uno"]
    for status in ("closed", "archived"):
        assert (await c.patch(f"/api/cases/{cid}", json={"status": status})).status_code == 200
        assert await values(c, "marcador") == []
    assert (await c.patch(f"/api/cases/{cid}", json={"status": "open"})).status_code == 200
    assert await values(c, "marcador") == ["marcador-uno"]


async def test_removed_member_sees_nothing(make_user: MakeClient, admin: Client) -> None:
    owner = await make_user("own")
    guest = await make_user("inv")
    cid, _ = await seed(owner, "Caso A", ["dato-comun"])
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    for role in ("viewer", "editor"):
        await owner.put(f"/api/cases/{cid}/members/{users['inv']}", json={"role": role})
        assert await values(guest, "dato-comun") == ["dato-comun"]
    await owner.delete(f"/api/cases/{cid}/members/{users['inv']}")
    assert await values(guest, "dato-comun") == []


async def test_admin_non_member_sees_nothing(make_user: MakeClient, admin: Client) -> None:
    a = await make_user("ana")
    cid, _ = await seed(a, "Caso A", ["dato-admin"])
    assert await values(admin, "dato-admin") == []
    # pero si es miembro, sí lo ve
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    r = await a.put(f"/api/cases/{cid}/members/{users['root']}", json={"role": "viewer"})
    assert r.status_code == 200, r.text
    assert await values(admin, "dato-admin") == ["dato-admin"]


@pytest.mark.parametrize("role", ["viewer", "auditor"])
async def test_global_read_only_roles_search_their_cases(
    make_user: MakeClient, admin: Client, role: str
) -> None:
    owner = await make_user("own")
    ro = await make_user("rol-ro", role)
    cid, _ = await seed(owner, "Caso A", ["lectura-solo"])
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    await owner.put(f"/api/cases/{cid}/members/{users['rol-ro']}", json={"role": "viewer"})
    assert await values(ro, "lectura-solo") == ["lectura-solo"]


@pytest.mark.parametrize("q", ["%", "___", "%%%", "_%_", "\\\\\\", "a%b", "x_z"])
async def test_wildcards_are_literal(make_user: MakeClient, q: str) -> None:
    c = await make_user("ana")
    await seed(c, "Caso A", ["abc", "a1b", "plain text", "xyz", "otro-valor"])
    if len(q) < 3:
        assert (await search(c, q)).status_code == 422
    else:
        assert await values(c, q) == []


async def test_literal_percent_and_underscore_are_found(make_user: MakeClient) -> None:
    c = await make_user("ana")
    await seed(c, "Caso A", ["tasa 100%_real", "ruta C:\\datos"])
    assert "tasa 100%_real" in await values(c, "100%_")
    assert "tasa 100%_real" in await values(c, "%_real")
    assert await values(c, "C:\\datos") == ["ruta C:\\datos"]


async def test_unicode(make_user: MakeClient) -> None:
    c = await make_user("ana")
    await seed(c, "Caso A", ["Ñandú Çaña", "東京タワー", "Москва", "😀😀😀 fiesta"])
    assert await values(c, "ñandú") == ["Ñandú Çaña"]
    assert await values(c, "ÑANDÚ") == ["Ñandú Çaña"]
    assert await values(c, "東京タ") == ["東京タワー"]
    assert await values(c, "москва") == ["Москва"]
    assert await values(c, "😀😀😀") == ["😀😀😀 fiesta"]


async def test_query_length_bounds(make_user: MakeClient) -> None:
    c = await make_user("ana")
    long200 = "x" * 200
    await seed(c, "Caso A", [long200 + "y"])
    assert (await search(c, "ab")).status_code == 422
    assert (await search(c, "   a ")).status_code == 422  # tras recortar, 1 carácter
    assert (await search(c, "")).status_code == 422
    assert (await c.get("/api/search")).status_code == 422
    assert (await search(c, "abc")).status_code == 200
    assert await values(c, long200) == [long200 + "y"]
    assert (await search(c, "x" * 201)).status_code == 422
    assert (await search(c, " " + "x" * 200 + " ")).status_code == 200  # el recorte va primero
    assert (await search(c, "ñ" * 200)).status_code == 200 and (
        await search(c, "ñ" * 201)
    ).status_code == 422


async def test_sql_injection_text_is_inert(make_user: MakeClient) -> None:
    c = await make_user("ana")
    await seed(c, "Caso A", ["normal"])
    for q in ["' OR 1=1 --", "'; DROP TABLE entities; --", '" OR ""="', "\x00abc"]:
        assert (await search(c, q)).status_code in (200, 422)
    assert await values(c, "' OR 1=1 --") == []
    assert await values(c, "normal") == ["normal"]


async def test_results_capped_at_50_with_truncated(make_user: MakeClient) -> None:
    c = await make_user("ana")
    await seed(c, "Caso A", [f"muestra {i:03d}" for i in range(60)])
    body = (await search(c, "muestra")).json()
    assert len(body["results"]) == 50 and body["truncated"] is True
    await seed(c, "Caso B", [f"exacto {i:03d}" for i in range(50)])
    body = (await search(c, "exacto")).json()
    assert len(body["results"]) == 50 and body["truncated"] is False


async def test_unauthenticated_is_401(anon: Client) -> None:
    assert (await search(anon, "abc")).status_code == 401


async def test_every_search_is_audited(make_user: MakeClient, audit_log: Any) -> None:
    c = await make_user("ana")
    cid, _ = await seed(c, "Caso A", ["auditable"])
    await search(c, "auditable")
    await search(c, "nada-que-ver")
    entries = [e for e in await audit_log() if e["action"] == "search.global"]
    assert len(entries) == 2
    by_q = {e["details"]["q"]: e for e in entries}
    assert by_q["auditable"]["details"] == {"q": "auditable", "results": 1, "cases": [cid]}
    assert by_q["auditable"]["actor"] == "ana"
    assert by_q["nada-que-ver"]["details"] == {"q": "nada-que-ver", "results": 0, "cases": []}
    # una consulta rechazada (422) no es una búsqueda
    await search(c, "ab")
    assert len([e for e in await audit_log() if e["action"] == "search.global"]) == 2


async def test_audit_only_lists_authorized_cases(make_user: MakeClient, audit_log: Any) -> None:
    a = await make_user("ana")
    b = await make_user("beto")
    ca, _ = await seed(a, "Caso A", ["compartido"])
    await seed(b, "Caso B", ["compartido"])
    await search(a, "compartido")
    e = next(e for e in await audit_log() if e["action"] == "search.global")
    assert e["details"]["cases"] == [ca] and e["details"]["results"] == 1


async def test_31st_search_in_a_minute_is_429(make_user: MakeClient) -> None:
    c = await make_user("ana")
    other = await make_user("beto")
    await seed(c, "Caso A", ["limite"])
    for _ in range(30):
        assert (await search(c, "limite")).status_code == 200
    r = await search(c, "limite")
    assert r.status_code == 429 and r.json()["detail"] == "rate_limited"
    # el límite es por usuario
    assert (await search(other, "limite")).status_code == 200


async def test_rate_limit_holds_under_concurrency(make_user: MakeClient) -> None:
    c = await make_user("ana")
    rs = await asyncio.gather(*(search(c, "abc") for _ in range(45)))
    codes = sorted(r.status_code for r in rs)
    assert codes.count(200) == 30 and codes.count(429) == 15
