"""Rutas del grafo: estado, registro y envío de operaciones (docs/api/F1.md §2, §3 y §5)."""

import json
import uuid

import pytest

from tests.conftest import AuditReader, Client, MakeClient
from tests.graph_api_helpers import add, id_map, new_graph, op, post, post_ok, state


async def test_empty_graph_state(admin: Client) -> None:
    _, gid = await new_graph(admin)
    assert await state(admin, gid) == {"version": 0, "entities": [], "links": []}


async def test_add_entities_and_state(admin: Client) -> None:
    _, gid = await new_graph(admin)
    body = await post_ok(
        admin, gid, 0, add("Ejemplo.com.", x=10, y=-5, note="nota", bookmark="red")
    )
    assert body["version"] == 1
    [res] = body["results"]
    assert res["seq"] == 1
    eid = id_map(res)["t0-Ejemplo.com."]
    st = await state(admin, gid)
    [e] = st["entities"]
    assert (
        e["id"] == eid
        and e["value_norm"] == "ejemplo.com"
        and e["properties"] == {"fqdn": "ejemplo.com"}
    )
    assert (e["x"], e["y"], e["note"], e["bookmark"], e["created_by"]) == (
        10.0,
        -5.0,
        "nota",
        "red",
        "root",
    )
    upsert = res["effects"][0]["entity"]
    assert upsert == e  # mismo formato en effects y en /state (fechas incluidas)


async def test_merge_via_api_and_id_map(admin: Client) -> None:
    _, gid = await new_graph(admin)
    first = await post_ok(admin, gid, 0, add("a.com", type_id="rastro.DNSName"))
    a_id = id_map(first["results"][0])["t0-a.com"]
    second = await post_ok(admin, gid, 1, add("A.COM.", note="hola"))
    [fx_up, fx_map] = second["results"][0]["effects"]
    assert fx_map == {"kind": "id_map", "tmp_id": "t0-A.COM.", "id": a_id, "merged": True}
    assert (
        fx_up["entity"]["type_id"] == "rastro.Domain"
        and fx_up["before"]["type_id"] == "rastro.DNSName"
    )
    assert len((await state(admin, gid))["entities"]) == 1


async def test_ops_since_returns_committed_ops(admin: Client) -> None:
    _, gid = await new_graph(admin)
    o1, o2 = add("a.com"), add("b.com")
    await post_ok(admin, gid, 0, o1, o2)
    r = await admin.get(f"/api/graphs/{gid}/ops", params={"since": 1})
    body = r.json()
    assert body["version"] == 2
    [c] = body["ops"]
    assert (c["seq"], c["op_id"], c["type"], c["author"], c["author_kind"]) == (
        2,
        o2["op_id"],
        "add_entities",
        "root",
        "user",
    )
    assert c["payload"] == o2["payload"] and c["effects"][0]["kind"] == "entity_upsert"
    page = (await admin.get(f"/api/graphs/{gid}/ops", params={"since": 0, "limit": 1})).json()
    assert page["version"] == 1 and len(page["ops"]) == 1
    for bad in ({"since": -1}, {"limit": 0}, {"limit": 5001}):
        assert (await admin.get(f"/api/graphs/{gid}/ops", params=bad)).status_code == 422


async def test_invalid_op_rejects_whole_batch_with_loc(admin: Client) -> None:
    _, gid = await new_graph(admin)
    r = await post(admin, gid, 0, add("ok.com"), add("bien.com", "no vale"))
    assert r.status_code == 422
    [err] = r.json()["detail"]
    assert (
        err["loc"] == ["ops", 1, "payload", "entities", 1, "value"]
        and err["type"] == "invalid_value"
    )
    assert await state(admin, gid) == {"version": 0, "entities": [], "links": []}


async def test_schema_errors_use_ops_loc_and_never_echo_input(admin: Client) -> None:
    _, gid = await new_graph(admin)
    secret = "valor-secreto-" + "x" * 3000
    r = await post(admin, gid, 0, add(secret))
    assert r.status_code == 422 and secret not in r.text
    assert r.json()["detail"][0]["loc"][:2] == ["ops", 0]
    bad = [
        {"base_version": 0, "ops": []},
        {"base_version": -1, "ops": [add("a.com")]},
        {"base_version": 0, "ops": [{**add("a.com"), "extra": 1}]},
        {"base_version": 0, "ops": [op("nope", {})]},
        {
            "base_version": 0,
            "ops": [op("move", {"positions": [{"id": "x", "x": float("1e300"), "y": 0}]})],
        },
        {"base_version": 0, "ops": [add("a.com", bookmark="pink")]},
        {"base_version": 0, "ops": [add("a\u0000.com")]},
    ]
    for body in bad:
        assert (await admin.post(f"/api/graphs/{gid}/ops", json=body)).status_code == 422, body
    raw = await admin.post(
        f"/api/graphs/{gid}/ops", content=b"{no json", headers={"content-type": "application/json"}
    )
    assert raw.status_code == 422


async def test_duplicate_op_ids_in_request(admin: Client) -> None:
    _, gid = await new_graph(admin)
    o = add("a.com")
    r = await post(admin, gid, 0, o, {**add("b.com"), "op_id": o["op_id"]})
    assert r.status_code == 422 and r.json()["detail"][0]["type"] == "duplicate_op_id"


async def test_csrf_required(admin: Client) -> None:
    _, gid = await new_graph(admin)
    r = await admin.post(
        f"/api/graphs/{gid}/ops",
        json={"base_version": 0, "ops": [add("a.com")]},
        headers={"X-Rastro-CSRF": ""},
    )
    assert r.status_code == 403 and r.json() == {"detail": "csrf"}


async def test_body_limit_is_5mib_only_on_ops(admin: Client) -> None:
    _, gid = await new_graph(admin)
    big = json.dumps(
        {"base_version": 0, "ops": [add(f"a{i}.com", note="n" * 90_000) for i in range(30)]}
    )
    assert 2_000_000 < len(big) < 5 * 1024 * 1024
    r = await admin.post(
        f"/api/graphs/{gid}/ops", content=big, headers={"content-type": "application/json"}
    )
    assert r.status_code == 200, r.text[:300]
    too_big = b'{"base_version":0,"ops":[]' + b" " * (5 * 1024 * 1024)
    r = await admin.post(
        f"/api/graphs/{gid}/ops", content=too_big, headers={"content-type": "application/json"}
    )
    assert r.status_code == 413

    async def chunks():  # sin Content-Length: el límite se cuenta al leer
        for _ in range(6):
            yield b" " * (1024 * 1024)

    r = await admin.post(
        f"/api/graphs/{gid}/ops", content=chunks(), headers={"content-type": "application/json"}
    )
    assert r.status_code == 413
    # El límite general (1 MiB) sigue igual en las demás rutas.
    r = await admin.patch(
        f"/api/graphs/{gid}",
        content=b"{" + b" " * 2_000_000 + b"}",
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 413


async def test_rbac(admin: Client, make_user: MakeClient) -> None:
    owner = await make_user("duena")
    case_id, gid = await new_graph(owner)
    viewer = await make_user("mirona")
    editor = await make_user("editora")
    stranger = await make_user("extrana")
    for uname, role in (("mirona", "viewer"), ("editora", "editor")):
        uid = (await admin.get("/api/users/lookup", params={"username": uname})).json()["id"]
        r = await owner.put(f"/api/cases/{case_id}/members/{uid}", json={"role": role})
        assert r.status_code == 200, r.text
    await post_ok(owner, gid, 0, add("a.com"))
    assert (await viewer.get(f"/api/graphs/{gid}/state")).status_code == 200
    assert (await viewer.get(f"/api/graphs/{gid}/ops")).status_code == 200
    assert (await post(viewer, gid, 1, add("b.com"))).status_code == 403
    assert (await post(editor, gid, 1, add("b.com"))).status_code == 200
    for path in ("state", "ops"):
        assert (await stranger.get(f"/api/graphs/{gid}/{path}")).status_code == 404
    assert (await post(stranger, gid, 2, add("c.com"))).status_code == 404
    assert (await admin.get(f"/api/graphs/{gid}/state")).status_code == 200
    assert (await owner.get(f"/api/graphs/{uuid.uuid4()}/state")).status_code == 404
    assert (await owner.get("/api/graphs/no-es-uuid/state")).status_code == 404
    gviewer = await make_user("lectora", role="viewer")
    uid = (await admin.get("/api/users/lookup", params={"username": "lectora"})).json()["id"]
    await owner.put(f"/api/cases/{case_id}/members/{uid}", json={"role": "editor"})
    assert (await post(gviewer, gid, 2, add("d.com"))).status_code == 403


async def test_audit_graph_ops(admin: Client, audit_log: AuditReader) -> None:
    case_id, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add("a.com"), op("move", {"positions": []}))
    [entry] = await audit_log(action="graph.ops")
    assert entry["case_id"] == case_id
    assert entry["details"] == {
        "graph_id": gid,
        "count": 2,
        "applied": 2,
        "types": ["add_entities", "move"],
    }


async def test_quota_exceeded(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    from rastro_api.core.graph import ops as engine

    monkeypatch.setattr(engine, "MAX_ENTITIES_PER_GRAPH", 2)
    _, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add("a.com", "b.com"))
    r = await post(admin, gid, 1, add("c.com"))
    assert r.status_code == 409 and r.json() == {"detail": "quota_exceeded"}
    await post_ok(admin, gid, 1, add("A.com"))  # fusionar no suma entidades


async def test_links_update_and_delete_cascade(admin: Client) -> None:
    _, gid = await new_graph(admin)
    res = await post_ok(
        admin,
        gid,
        0,
        add("a.com", "b.com"),
        op(
            "add_links",
            {
                "links": [
                    {"tmp_id": "l", "source_id": "t0-a.com", "target_id": "t1-b.com", "label": "x"}
                ]
            },
        ),
    )
    ids = id_map(res["results"][0])
    lid = id_map(res["results"][1])["l"]
    await post_ok(
        admin,
        gid,
        2,
        op("update_link", {"id": lid, "set": {"style": "dashed", "color": "#ff0000"}}),
    )
    [link] = (await state(admin, gid))["links"]
    assert (link["style"], link["color"], link["source_id"]) == (
        "dashed",
        "#ff0000",
        ids["t0-a.com"],
    )
    res = await post_ok(
        admin, gid, 3, op("delete", {"entity_ids": [ids["t0-a.com"]], "link_ids": []})
    )
    assert [f["kind"] for f in res["results"][0]["effects"]] == ["link_delete", "entity_delete"]
    st = await state(admin, gid)
    assert len(st["entities"]) == 1 and st["links"] == []
