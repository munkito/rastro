"""F3b/B2: preferencias por grafo y usuario (filtros, vistas, viewlet, colecciones)."""

import asyncio
import json
from typing import Any

import pytest

from tests.conftest import Client, MakeClient
from tests.graph_api_helpers import new_graph

GOOD: dict[str, Any] = {
    "filters": [{"name": "Dominios", "filter": {"type": "rastro.Domain", "min": 2}}],
    "views": [
        {"name": "Grado", "property": "degree", "scale": "log", "size": True, "color": False}
    ],
    "viewlet": {"kind": "view", "view": "Grado"},
    "collections": {"threshold": 40, "ungrouped": ["c1", "c2"]},
}


async def test_get_defaults_to_empty(make_user: MakeClient) -> None:
    c = await make_user("ana")
    _, gid = await new_graph(c)
    r = await c.get(f"/api/graphs/{gid}/prefs")
    assert r.status_code == 200 and r.json() == {"data": {}, "updated_at": None}


async def test_put_roundtrip_and_replace(make_user: MakeClient) -> None:
    c = await make_user("ana")
    _, gid = await new_graph(c)
    r = await c.put(f"/api/graphs/{gid}/prefs", json=GOOD)
    assert r.status_code == 200 and r.json()["data"] == GOOD and r.json()["updated_at"]
    assert (await c.get(f"/api/graphs/{gid}/prefs")).json()["data"] == GOOD
    # sustituye entero, con los valores por defecto del resto
    r = await c.put(f"/api/graphs/{gid}/prefs", json={"viewlet": None})
    assert r.json()["data"] == {
        "filters": [],
        "views": [],
        "viewlet": None,
        "collections": {"threshold": 25, "ungrouped": []},
    }


async def test_prefs_are_per_user(make_user: MakeClient, admin: Client) -> None:
    owner = await make_user("own")
    other = await make_user("oth")
    case_id, gid = await new_graph(owner)
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    await owner.put(f"/api/cases/{case_id}/members/{users['oth']}", json={"role": "viewer"})
    await owner.put(f"/api/graphs/{gid}/prefs", json=GOOD)
    # el otro usuario (miembro) no ve las del dueño y las suyas no pisan las del dueño
    assert (await other.get(f"/api/graphs/{gid}/prefs")).json()["data"] == {}
    mine = {"collections": {"threshold": 100}}
    assert (await other.put(f"/api/graphs/{gid}/prefs", json=mine)).status_code == 200
    assert (await owner.get(f"/api/graphs/{gid}/prefs")).json()["data"] == GOOD
    assert (await other.get(f"/api/graphs/{gid}/prefs")).json()["data"]["collections"] == {
        "threshold": 100,
        "ungrouped": [],
    }


@pytest.mark.parametrize("role", ["viewer", "auditor"])
async def test_read_only_roles_can_save(make_user: MakeClient, admin: Client, role: str) -> None:
    owner = await make_user("own")
    ro = await make_user("rol-ro", role)
    case_id, gid = await new_graph(owner)
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    member_role = "viewer"
    await owner.put(f"/api/cases/{case_id}/members/{users['rol-ro']}", json={"role": member_role})
    assert (await ro.put(f"/api/graphs/{gid}/prefs", json=GOOD)).status_code == 200
    # y no cambia el grafo
    assert (await ro.get(f"/api/graphs/{gid}/state")).json()["version"] == 0


async def test_no_case_access_is_404(make_user: MakeClient) -> None:
    owner = await make_user("own")
    stranger = await make_user("str")
    _, gid = await new_graph(owner)
    assert (await stranger.get(f"/api/graphs/{gid}/prefs")).status_code == 404
    assert (await stranger.put(f"/api/graphs/{gid}/prefs", json=GOOD)).status_code == 404
    for bad in ("no-es-uuid", "00000000-0000-0000-0000-000000000000"):
        assert (await owner.get(f"/api/graphs/{bad}/prefs")).status_code == 404
        assert (await owner.put(f"/api/graphs/{bad}/prefs", json=GOOD)).status_code == 404
    # el extraño no dejó nada escrito
    assert (await owner.get(f"/api/graphs/{gid}/prefs")).json()["data"] == {}


async def test_removed_member_loses_access(make_user: MakeClient, admin: Client) -> None:
    owner = await make_user("own")
    ex = await make_user("exm")
    case_id, gid = await new_graph(owner)
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    await owner.put(f"/api/cases/{case_id}/members/{users['exm']}", json={"role": "editor"})
    assert (await ex.put(f"/api/graphs/{gid}/prefs", json=GOOD)).status_code == 200
    await owner.delete(f"/api/cases/{case_id}/members/{users['exm']}")
    assert (await ex.get(f"/api/graphs/{gid}/prefs")).status_code == 404


async def test_unauthenticated_and_csrf(make_user: MakeClient, anon: Client) -> None:
    c = await make_user("ana")
    _, gid = await new_graph(c)
    assert (await anon.get(f"/api/graphs/{gid}/prefs")).status_code == 401
    assert (await anon.put(f"/api/graphs/{gid}/prefs", json=GOOD)).status_code == 401
    c.headers.pop("X-Rastro-CSRF")
    assert (await c.put(f"/api/graphs/{gid}/prefs", json=GOOD)).status_code == 403


async def test_oversized_is_rejected(make_user: MakeClient) -> None:
    c = await make_user("ana")
    _, gid = await new_graph(c)
    # 50 filtros de ~1,6 KiB caben; 50 de ~2 KiB pasan de 64 KiB
    big = {"filters": [{"name": f"f{i}", "filter": {"x": "a" * 2000}} for i in range(50)]}
    assert len(json.dumps(big)) > 64 * 1024
    r = await c.put(f"/api/graphs/{gid}/prefs", json=big)
    assert r.status_code == 413
    # un cuerpo enorme se corta por el límite del middleware
    huge = {"filters": [{"name": "f", "filter": {"x": "a" * 300_000}}]}
    assert (await c.put(f"/api/graphs/{gid}/prefs", json=huge)).status_code == 413
    assert (await c.get(f"/api/graphs/{gid}/prefs")).json()["data"] == {}
    ok = {"filters": [{"name": f"f{i}", "filter": {"x": "a" * 1000}} for i in range(50)]}
    assert (await c.put(f"/api/graphs/{gid}/prefs", json=ok)).status_code == 200


BAD: list[tuple[str, Any]] = [
    ("extra top", {"otro": 1}),
    ("extra nested", {"collections": {"threshold": 30, "extra": 1}}),
    ("extra filter", {"filters": [{"name": "a", "filter": {}, "x": 1}]}),
    ("51 filters", {"filters": [{"name": f"f{i}", "filter": {}} for i in range(51)]}),
    (
        "21 views",
        {
            "views": [
                {"name": f"v{i}", "property": "", "scale": "log", "size": True, "color": True}
                for i in range(21)
            ]
        },
    ),
    ("empty name", {"filters": [{"name": "", "filter": {}}]}),
    ("81 name", {"filters": [{"name": "a" * 81, "filter": {}}]}),
    ("filter not dict", {"filters": [{"name": "a", "filter": [1]}]}),
    (
        "bad scale",
        {"views": [{"name": "a", "property": "p", "scale": "sqrt", "size": True, "color": True}]},
    ),
    (
        "101 property",
        {
            "views": [
                {"name": "a", "property": "p" * 101, "scale": "log", "size": True, "color": True}
            ]
        },
    ),
    (
        "size not bool",
        {"views": [{"name": "a", "property": "p", "scale": "log", "size": "yes", "color": True}]},
    ),
    ("bad kind", {"viewlet": {"kind": "magic", "view": None}}),
    ("viewlet extra", {"viewlet": {"kind": "degree", "z": 1}}),
    ("threshold 4", {"collections": {"threshold": 4}}),
    ("threshold 501", {"collections": {"threshold": 501}}),
    ("threshold str", {"collections": {"threshold": "30"}}),
    ("threshold float", {"collections": {"threshold": 30.5}}),
    ("1001 ungrouped", {"collections": {"ungrouped": [str(i) for i in range(1001)]}}),
    ("201 ungrouped id", {"collections": {"ungrouped": ["a" * 201]}}),
    ("ungrouped int", {"collections": {"ungrouped": [1]}}),
    ("list body", [1, 2]),
    ("null body", None),
    ("str body", "hola"),
]


@pytest.mark.parametrize(("label", "body"), BAD, ids=[b[0] for b in BAD])
async def test_invalid_bodies_are_422(make_user: MakeClient, label: str, body: Any) -> None:
    c = await make_user("ana")
    _, gid = await new_graph(c)
    r = await c.put(f"/api/graphs/{gid}/prefs", json=body)
    assert r.status_code == 422, label
    assert all("input" not in e for e in r.json()["detail"])


async def test_boundaries_accepted(make_user: MakeClient) -> None:
    c = await make_user("ana")
    _, gid = await new_graph(c)
    body = {
        "filters": [{"name": "a" * 80, "filter": {}} for _ in range(50)],
        "views": [
            {"name": "é", "property": "p" * 100, "scale": "linear", "size": False, "color": True}
        ]
        * 20,
        "viewlet": {"kind": "pagerank"},
        "collections": {"threshold": 5, "ungrouped": ["u" * 200] * 1000},
    }
    assert len(json.dumps(body)) < 64 * 1024 + 300_000
    r = await c.put(f"/api/graphs/{gid}/prefs", json=body)
    assert r.status_code in (200, 413)  # ungrouped de 200 KB: depende del tamaño final
    body["collections"] = {"threshold": 500, "ungrouped": ["u" * 20] * 1000}
    assert (await c.put(f"/api/graphs/{gid}/prefs", json=body)).status_code == 200


async def test_malformed_json_and_deep_nesting(make_user: MakeClient) -> None:
    c = await make_user("ana")
    _, gid = await new_graph(c)
    r = await c.put(
        f"/api/graphs/{gid}/prefs",
        content=b'{"filters": [',
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 422
    deep: Any = {}
    for _ in range(40):
        deep = {"a": deep}
    r = await c.put(f"/api/graphs/{gid}/prefs", json={"filters": [{"name": "a", "filter": deep}]})
    assert r.status_code == 422


async def test_concurrent_puts_last_write_wins(make_user: MakeClient) -> None:
    c = await make_user("ana")
    _, gid = await new_graph(c)
    bodies = [{"collections": {"threshold": 5 + i}} for i in range(12)]
    rs = await asyncio.gather(*(c.put(f"/api/graphs/{gid}/prefs", json=b) for b in bodies))
    assert all(r.status_code == 200 for r in rs)
    final = (await c.get(f"/api/graphs/{gid}/prefs")).json()["data"]["collections"]["threshold"]
    assert final in range(5, 17)
    # una escritura posterior siempre gana
    await c.put(f"/api/graphs/{gid}/prefs", json={"collections": {"threshold": 99}})
    assert (await c.get(f"/api/graphs/{gid}/prefs")).json()["data"]["collections"][
        "threshold"
    ] == 99


async def test_prefs_leave_no_audit_and_die_with_graph(
    make_user: MakeClient, audit_log: Any
) -> None:
    c = await make_user("ana")
    _, gid = await new_graph(c)
    before = len(await audit_log())
    await c.put(f"/api/graphs/{gid}/prefs", json=GOOD)
    await c.get(f"/api/graphs/{gid}/prefs")
    assert len(await audit_log()) == before
    assert (await c.delete(f"/api/graphs/{gid}")).status_code == 204
    assert (await c.get(f"/api/graphs/{gid}/prefs")).status_code == 404
