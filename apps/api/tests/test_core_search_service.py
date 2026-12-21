"""E2 (F7): servicio de búsqueda global con filtros opcionales que respetan la pertenencia."""

import uuid

from rastro_api.core.search.service import MAX_RESULTS, search_entities
from tests.conftest import MakeClient
from tests.svc_support import seed_case, session, user_named


async def test_returns_hits_in_open_member_cases(make_user: MakeClient) -> None:
    c = await make_user("ana")
    cid, gid = await seed_case(c, "Caso A", ["Calle Mayor 1", "Otra cosa"])
    async with session() as db:
        res = await search_entities(db, await user_named(db, "ana"), "mayor")
    assert res.truncated is False
    assert [h.value for h in res.hits] == ["Calle Mayor 1"]
    hit = res.hits[0]
    assert str(hit.case_id) == cid and str(hit.graph_id) == gid and hit.case_name == "Caso A"


async def test_filters_case_graph_and_type(make_user: MakeClient) -> None:
    c = await make_user("ana")
    cid_a, _ = await seed_case(c, "A", ["alfa uno"])
    _cid_b, gid_b = await seed_case(c, "B", ["alfa dos"], type_id="rastro.Person")
    async with session() as db:
        me = await user_named(db, "ana")
        by_case = await search_entities(db, me, "alfa", case_id=uuid.UUID(cid_a))
        by_graph = await search_entities(db, me, "alfa", graph_id=uuid.UUID(gid_b))
        by_type = await search_entities(db, me, "alfa", type_id="rastro.Person")
        both = await search_entities(
            db, me, "alfa", case_id=uuid.UUID(cid_a), type_id="rastro.Person"
        )
    assert [h.value for h in by_case.hits] == ["alfa uno"]
    assert [h.value for h in by_graph.hits] == ["alfa dos"]
    assert [h.value for h in by_type.hits] == ["alfa dos"]
    assert both.hits == []


async def test_filters_never_widen_membership(make_user: MakeClient) -> None:
    a = await make_user("ana")
    b = await make_user("beto")
    cid_a, gid_a = await seed_case(a, "A", ["secreto"])
    await seed_case(b, "B", ["secreto"])
    async with session() as db:
        beto = await user_named(db, "beto")
        r1 = await search_entities(db, beto, "secreto", case_id=uuid.UUID(cid_a))
        r2 = await search_entities(db, beto, "secreto", graph_id=uuid.UUID(gid_a))
        r3 = await search_entities(db, beto, "secreto")
    assert r1.hits == [] and r2.hits == []
    assert [h.case_name for h in r3.hits] == ["B"]


async def test_admin_not_member_sees_nothing_and_closed_cases_skipped(
    make_user: MakeClient, admin: object
) -> None:
    c = await make_user("ana")
    cid, _ = await seed_case(c, "A", ["zeta uno"])
    async with session() as db:
        root = await user_named(db, "root")
        assert (await search_entities(db, root, "zeta")).hits == []
    assert (await c.patch(f"/api/cases/{cid}", json={"status": "closed"})).status_code == 200
    async with session() as db:
        assert (await search_entities(db, await user_named(db, "ana"), "zeta")).hits == []


async def test_limit_truncates_and_is_capped(make_user: MakeClient) -> None:
    c = await make_user("ana")
    await seed_case(c, "A", [f"punto {i}" for i in range(5)])
    async with session() as db:
        me = await user_named(db, "ana")
        res = await search_entities(db, me, "punto", limit=2)
        big = await search_entities(db, me, "punto", limit=10_000)
    assert len(res.hits) == 2 and res.truncated is True
    assert len(big.hits) == 5 and big.truncated is False and MAX_RESULTS == 50


async def test_writes_audit_entry(make_user: MakeClient, audit_log: object) -> None:
    c = await make_user("ana")
    await seed_case(c, "A", ["auditame"])
    async with session() as db:
        await search_entities(db, await user_named(db, "ana"), "auditame")
        await db.commit()
    entries = await audit_log(action="search.global")  # type: ignore[operator]
    assert entries and entries[0]["details"]["results"] == 1
