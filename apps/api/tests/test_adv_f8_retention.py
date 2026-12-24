"""Adversarial, blind tests for F8-02/F8-03 (retention warnings and purge)."""

import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import text

from rastro_api.db.base import get_engine
from rastro_api.main import app
from rastro_worker.retention_tick import run as sweep
from tests.conftest import AuditReader, Client, MakeClient
from tests.graph_api_helpers import add, id_map, new_graph, op, post, post_ok, state

SECRET = "Zacarias Quimbaya Unico"  # personal value we must not find after the purge
TODAY = datetime.now(UTC).date()


def ctx() -> dict[str, Any]:
    return {"redis": app.state.redis, "catalog": app.state.catalog, "formats": app.state.formats}


async def sql(q: str, **p: Any) -> list[Any]:
    async with get_engine().begin() as conn:
        res = await conn.execute(text(q), p)
        return list(res.fetchall()) if res.returns_rows else []


async def set_ret(cid: str, d: date) -> None:
    await sql("UPDATE cases SET retention_until=:d WHERE id=:c", d=d, c=uuid.UUID(cid))


async def purge(c: Client, cid: str, name: str | None = None, **kw: Any) -> Any:
    params = {} if name is None else {"confirm": name}
    return await c.post(f"/api/admin/retention/{cid}/purge", params=params, **kw)


async def person_case(c: Client) -> tuple[dict[str, Any], str, dict[str, str]]:
    """Case with a Person (+ properties), a Domain and a link between them."""
    cid, gid = await new_graph(c)
    case = (await c.get(f"/api/cases/{cid}")).json()
    r = await post_ok(
        c,
        gid,
        0,
        add(SECRET, type_id="rastro.Person", properties={"nickname": "Apodo Raro 77"}),
        add("keep.example.com"),
        op(
            "add_links",
            {
                "links": [
                    {
                        "tmp_id": "l",
                        "source_id": "t0-" + SECRET,
                        "target_id": "t0-keep.example.com",
                        "label": "etiqueta-secreta-xyz",
                    }
                ]
            },
        ),
    )
    ids = id_map(r["results"][0]) | id_map(r["results"][1])
    await post_ok(
        c,
        gid,
        3,
        op("update_entity", {"id": ids["t0-" + SECRET], "set": {"note": "nota-privada-123"}}),
    )
    return case, gid, ids


async def expire(cid: str, days_ago: int = 30) -> None:
    await set_ret(cid, TODAY - timedelta(days=days_ago))


async def notes(c: Client) -> list[dict[str, Any]]:
    r = (await c.get("/api/notifications")).json()
    return [n for n in r["items"] if n["kind"] == "retention_warning"]


# --- warnings -------------------------------------------------------------------------------


async def test_warning_boundaries_and_idempotence(admin: Client) -> None:
    cases = {}
    for days in (31, 30, 29, 8, 7, 6, 1, 0):
        cid, _ = await new_graph(admin)
        await set_ret(cid, TODAY + timedelta(days=days))
        cases[days] = cid
    await sweep(ctx(), today=TODAY)
    await sweep(ctx(), today=TODAY)  # second run: nothing new
    got = await notes(admin)
    by_case: dict[str, list[int]] = {}
    for n in got:
        by_case.setdefault(n["payload"]["case_id"], []).append(n["payload"]["stage"])
    # §2.19: a case entering mid-window gets only the nearest stage ahead of it (catch-up)
    for days, want in ((30, [30]), (29, [30]), (8, [30]), (7, [7]), (6, [7]), (1, [7]), (0, [0])):
        assert by_case.get(cases[days]) == want, (days, by_case.get(cases[days]))
    assert cases[31] not in by_case
    p = next(n for n in got if n["payload"]["case_id"] == cases[30])["payload"]
    assert p["days_left"] == 30 and p["retention_until"] == str(TODAY + timedelta(30))
    assert p["purge_on"] == str(TODAY + timedelta(37))


async def test_warning_not_in_other_users_inbox_nor_named(
    admin: Client, make_user: MakeClient
) -> None:
    other = await make_user("outsider", "analyst")
    cid, _ = await new_graph(admin)
    name = (await admin.get(f"/api/cases/{cid}")).json()["name"]
    await set_ret(cid, TODAY + timedelta(days=7))
    await sweep(ctx(), today=TODAY)
    assert [n for n in await notes(other)] == []
    mine = await notes(admin)
    assert len(mine) == 1 and name not in str(mine[0])


async def test_extension_requeues_warnings_and_is_audited(
    admin: Client, audit_log: AuditReader
) -> None:
    cid, _ = await new_graph(admin)
    await set_ret(cid, TODAY + timedelta(days=7))
    await sweep(ctx(), today=TODAY)
    new = TODAY + timedelta(days=30)
    r = await admin.patch(f"/api/cases/{cid}", json={"retention_until": str(new)})
    assert r.status_code == 200, r.text
    ev = [e for e in await audit_log() if e["action"] == "case.retention_changed"]
    assert len(ev) == 1 and ev[0]["details"]["to"] == str(new)
    await sweep(ctx(), today=TODAY)
    stages = sorted(n["payload"]["stage"] for n in await notes(admin))
    assert stages == [7, 30]


async def test_warned_case_with_past_review_date_and_purged_case_get_nothing(
    admin: Client,
) -> None:
    cid, _ = await new_graph(admin)
    await set_ret(cid, TODAY + timedelta(days=30))
    await sql(
        "UPDATE cases SET review_date=:d WHERE id=:c",
        d=TODAY - timedelta(days=400),
        c=uuid.UUID(cid),
    )
    await sql("UPDATE cases SET purged_at=now() WHERE id=:c", c=uuid.UUID(cid))
    await sweep(ctx(), today=TODAY)
    assert await notes(admin) == []


# --- purge endpoint -------------------------------------------------------------------------


async def test_confirm_variants_rejected(admin: Client) -> None:
    case, gid, _ = await person_case(admin)
    await expire(case["id"])
    name = case["name"]
    for bad in (name.upper(), name + " ", " " + name, name[:-1], "", "x" * 201):
        r = await purge(admin, case["id"], bad)
        assert r.status_code in (400, 422), (bad, r.status_code)
        if bad != "x" * 201 and bad != "":
            assert r.json()["detail"] == "confirm_mismatch"
    assert (await purge(admin, case["id"])).status_code == 422
    assert (await purge(admin, str(uuid.uuid4()), name)).status_code == 404
    assert (await purge(admin, "no-uuid", name)).status_code == 404
    assert len((await state(admin, gid))["entities"]) == 2  # nothing was touched


async def test_roles_cannot_purge_or_list(
    admin: Client, make_user: MakeClient, anon: Client
) -> None:
    case, gid, _ = await person_case(admin)
    await expire(case["id"])
    for role in ("analyst", "viewer", "auditor"):
        u = await make_user(f"u-{role}", role)
        assert (await purge(u, case["id"], case["name"])).status_code == 403
        assert (await u.get("/api/admin/retention")).status_code == 403
    assert (await purge(anon, case["id"], case["name"])).status_code == 401
    assert (await anon.get("/api/admin/retention")).status_code == 401
    r = await anon.post(
        f"/api/admin/retention/{case['id']}/purge",
        params={"confirm": case["name"]},
        headers={"X-Rastro-CSRF": ""},
    )
    assert r.status_code in (401, 403)
    assert (await state(admin, gid))["entities"]


async def test_not_expired_boundaries(admin: Client) -> None:
    case, _gid, _ = await person_case(admin)
    cid, name = case["id"], case["name"]
    await set_ret(cid, TODAY + timedelta(days=1))
    r = await purge(admin, cid, name)
    assert r.status_code == 409 and r.json()["detail"] == "not_expired"
    items = (await admin.get("/api/admin/retention")).json()["items"]
    assert cid not in [i["case_id"] for i in items]
    await set_ret(cid, TODAY)  # expires today: purgeable now (inside grace)
    items = (await admin.get("/api/admin/retention")).json()
    mine = next(i for i in items["items"] if i["case_id"] == cid)
    assert mine["due"] is False and mine["purge_on"] == str(TODAY + timedelta(days=7))
    await set_ret(cid, TODAY - timedelta(days=7))
    mine = next(
        i for i in (await admin.get("/api/admin/retention")).json()["items"] if i["case_id"] == cid
    )
    assert mine["due"] is True
    await set_ret(cid, TODAY - timedelta(days=6))
    mine = next(
        i for i in (await admin.get("/api/admin/retention")).json()["items"] if i["case_id"] == cid
    )
    assert mine["due"] is False
    await set_ret(cid, TODAY)
    assert (await purge(admin, cid, name)).status_code == 200


async def test_purge_twice_and_listing(admin: Client, audit_log: AuditReader) -> None:
    case, _gid, _ = await person_case(admin)
    await expire(case["id"])
    r = await purge(admin, case["id"], case["name"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["trigger"] == "manual" and body["entities"] >= 1 and body["links"] >= 1
    assert SECRET not in r.text
    r2 = await purge(admin, case["id"], case["name"])
    assert r2.status_code == 409 and r2.json()["detail"] == "already_purged"
    ev = [e for e in await audit_log() if e["action"] == "case.retention_purged"]
    assert len(ev) == 1 and ev[0]["details"]["trigger"] == "manual"
    assert SECRET not in str(ev[0]) and "Apodo" not in str(ev[0])
    got = (await admin.get(f"/api/cases/{case['id']}")).json()
    assert got["purged_at"] and got["status"] == "archived"
    items = (await admin.get("/api/admin/retention")).json()["items"]
    assert case["id"] not in [i["case_id"] for i in items]
    # sweep after: nothing new, no second purge event
    await sweep(ctx(), today=TODAY)
    ev = [e for e in await audit_log() if e["action"] == "case.retention_purged"]
    assert len(ev) == 1


async def test_purge_removes_personal_keeps_rest_and_leaves_no_trace(admin: Client) -> None:
    case, gid, _ids = await person_case(admin)
    # also add and then delete another person: its log rows must be redacted too
    r = await post_ok(admin, gid, 4, add("Borrada Antes Persona", type_id="rastro.Person"))
    pid = id_map(r["results"][0])["t0-Borrada Antes Persona"]
    await post_ok(admin, gid, 5, op("delete", {"entity_ids": [pid], "link_ids": []}))
    await expire(case["id"])
    assert (await purge(admin, case["id"], case["name"])).status_code == 200
    st = await state(admin, gid)
    assert [e["value"] for e in st["entities"]] == ["keep.example.com"]
    assert st["links"] == []
    tokens = (
        SECRET,
        SECRET.lower(),
        "Apodo Raro 77",
        "etiqueta-secreta-xyz",
        "nota-privada-123",
        "Borrada Antes Persona",
    )
    gid_u = uuid.UUID(gid)
    for table in ("graph_ops", "entities", "entity_history", "links"):
        rows = await sql(f"SELECT t::text FROM {table} t WHERE graph_id=:g", g=gid_u)  # noqa: S608
        blob = " ".join(r[0] for r in rows).lower()
        for tok in tokens:
            assert tok.lower() not in blob, (table, tok)
    # API log view is redacted too
    ops = (await admin.get(f"/api/graphs/{gid}/ops", params={"since": 0})).text
    for tok in tokens:
        assert tok.lower() not in ops.lower(), tok
    assert "keep.example.com" in ops  # non-personal values stay readable


async def test_unknown_type_treated_as_personal(admin: Client) -> None:
    cid, gid = await new_graph(admin)
    r = await post_ok(admin, gid, 0, add("ghost-value-abc.example.com"), add("stay.example.com"))
    gone = id_map(r["results"][0])["t0-ghost-value-abc.example.com"]
    await sql("UPDATE entities SET type_id='gone.Package' WHERE id=:i", i=uuid.UUID(gone))
    await expire(cid)
    name = (await admin.get(f"/api/cases/{cid}")).json()["name"]
    assert (await purge(admin, cid, name)).status_code == 200
    vals = [e["value"] for e in (await state(admin, gid))["entities"]]
    assert vals == ["stay.example.com"]
    rows = await sql(
        "SELECT payload::text||effects::text FROM graph_ops WHERE graph_id=:g", g=uuid.UUID(gid)
    )
    assert "ghost-value-abc" not in " ".join(r[0] for r in rows)


# --- read-only after purge ------------------------------------------------------------------


async def purged(admin: Client) -> tuple[dict[str, Any], str, dict[str, str]]:
    case, gid, ids = await person_case(admin)
    await expire(case["id"])
    assert (await purge(admin, case["id"], case["name"])).status_code == 200
    return case, gid, ids


async def test_purged_case_rejects_writes(admin: Client) -> None:
    case, gid, ids = await purged(admin)
    v = (await state(admin, gid)).get("version", 0)
    r = await post(admin, gid, v, add("new.example.com"))
    assert r.status_code == 409 and r.json()["detail"] == "case_purged", r.text
    r = await post(admin, gid, 0, add("new.example.com", type_id="rastro.Person"))
    assert r.status_code == 409 and r.json()["detail"] == "case_purged"
    # restore of a purged entity: never 200
    r = await post(
        admin,
        gid,
        v,
        op(
            "restore",
            {
                "entities": [
                    {"id": ids["t0-" + SECRET], "type_id": "rastro.Person", "value": SECRET}
                ],
                "links": [],
            },
        ),
    )
    assert r.status_code in (409, 422), r.text
    r = await admin.post(
        f"/api/graphs/{gid}/runs",
        json={"transform_id": "core.dns.a", "entity_ids": [ids["t0-keep.example.com"]]},
    )
    assert r.status_code == 409 and r.json()["detail"] == "case_purged", r.text
    r = await admin.post(
        f"/api/graphs/{gid}/machine-runs", json={"machine_id": "x", "entity_ids": []}
    )
    assert r.status_code in (409, 422), r.text
    r = await admin.post(
        f"/api/graphs/{gid}/imports",
        params={"filename": "a.csv"},
        content=b"a;b\n1;2\n",
        headers={"Content-Type": "application/octet-stream"},
    )
    assert r.status_code == 409 and r.json()["detail"] == "case_purged", r.text
    assert (await admin.get(f"/api/graphs/{gid}/state")).status_code == 200  # reads still work
    # patching the case does not un-purge it
    r = await admin.patch(
        f"/api/cases/{case['id']}", json={"retention_until": str(TODAY + timedelta(400))}
    )
    got = (await admin.get(f"/api/cases/{case['id']}")).json()
    assert got["purged_at"]
    assert (await post(admin, gid, v, add("again.example.com"))).status_code == 409


async def test_purged_case_not_repurged_or_warned(admin: Client) -> None:
    case, _, _ = await purged(admin)
    await set_ret(case["id"], TODAY + timedelta(days=7))
    await sweep(ctx(), today=TODAY)
    assert await notes(admin) == []
    r = await purge(admin, case["id"], case["name"])
    assert r.status_code == 409 and r.json()["detail"] in ("already_purged", "not_expired")


# --- sweep ----------------------------------------------------------------------------------


async def test_sweep_grace_boundary_and_extension_wins(admin: Client) -> None:
    a, _ga, _ = await person_case(admin)
    b, gb, _ = await person_case(admin)
    c, gc, _ = await person_case(admin)
    await set_ret(a["id"], TODAY - timedelta(days=7))  # exactly grace
    await set_ret(b["id"], TODAY - timedelta(days=6))  # one day short
    await set_ret(c["id"], TODAY - timedelta(days=30))
    r = await admin.patch(
        f"/api/cases/{c['id']}", json={"retention_until": str(TODAY + timedelta(days=5))}
    )
    assert r.status_code == 200, r.text  # expired cases may be extended
    await sweep(ctx(), today=TODAY)
    await sweep(ctx(), today=TODAY)
    assert (await admin.get(f"/api/cases/{a['id']}")).json()["purged_at"]
    assert not (await admin.get(f"/api/cases/{b['id']}")).json()["purged_at"]
    assert not (await admin.get(f"/api/cases/{c['id']}")).json()["purged_at"]
    assert len((await state(admin, gb))["entities"]) == 2
    assert len((await state(admin, gc))["entities"]) == 2


async def test_patch_cannot_set_past_date(admin: Client) -> None:
    cid, _ = await new_graph(admin)
    r = await admin.patch(f"/api/cases/{cid}", json={"retention_until": str(TODAY - timedelta(1))})
    assert r.status_code == 422


# --- concurrency ----------------------------------------------------------------------------


async def test_two_purges_at_once(admin: Client) -> None:
    case, _gid, _ = await person_case(admin)
    await expire(case["id"])
    rs = await asyncio.gather(*[purge(admin, case["id"], case["name"]) for _ in range(4)])
    codes = sorted(r.status_code for r in rs)
    assert codes.count(200) == 1, codes
    assert all(
        r.json()["detail"] in ("already_purged", "catalog_changed")
        for r in rs
        if r.status_code != 200
    )
    rows = await sql(
        "SELECT count(*) FROM audit_log WHERE action='case.retention_purged'"
        " AND details::text LIKE :c",
        c=f"%{case['id']}%",
    )
    assert rows[0][0] <= 1


async def test_ops_racing_purge_leave_no_personal_entity(admin: Client) -> None:
    case, gid, _ = await person_case(admin)
    await expire(case["id"])

    async def writer(i: int) -> int:
        r = await post(admin, gid, 0, add(f"race{i}-persona", type_id="rastro.Person"))
        return r.status_code

    res = await asyncio.gather(
        purge(admin, case["id"], case["name"]), *[writer(i) for i in range(6)]
    )
    assert res[0].status_code == 200
    assert set(res[1:]) <= {200, 409}, res[1:]
    left = await sql(
        "SELECT value FROM entities WHERE graph_id=:g AND type_id LIKE 'rastro.Person'",
        g=uuid.UUID(gid),
    )
    assert left == []
    # after the dust settles every later write is refused
    assert (await post(admin, gid, 0, add("late.example.com"))).status_code == 409


async def test_many_personal_entities(admin: Client) -> None:
    cid, gid = await new_graph(admin)
    vals = [f"Persona Masiva {i:04d}" for i in range(300)]
    await post_ok(admin, gid, 0, add(*vals, type_id="rastro.Person"))
    await expire(cid)
    name = (await admin.get(f"/api/cases/{cid}")).json()["name"]
    r = await purge(admin, cid, name)
    assert r.status_code == 200 and r.json()["entities"] == 300
    rows = await sql(
        "SELECT count(*) FROM graph_ops WHERE graph_id=:g"
        " AND (payload::text||effects::text) LIKE '%Persona Masiva%'",
        g=uuid.UUID(gid),
    )
    assert rows[0][0] == 0
