"""`GET /state?format=columns`: los mismos datos que `/state`, en filas y con los campos aparte."""

from typing import Any

from tests.conftest import Client, MakeClient
from tests.graph_api_helpers import add, id_map, new_graph, op, post_ok, state


async def columns(client: Client, gid: str) -> dict[str, Any]:
    r = await client.get(f"/api/graphs/{gid}/state", params={"format": "columns"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/json")
    body: dict[str, Any] = r.json()
    return body


def rows_to_dicts(fields: list[str], rows: list[list[Any]]) -> list[dict[str, Any]]:
    assert all(len(row) == len(fields) for row in rows)
    return [dict(zip(fields, row, strict=True)) for row in rows]


async def test_columns_carry_the_same_state(admin: Client) -> None:
    _, gid = await new_graph(admin)
    res = await post_ok(
        admin,
        gid,
        0,
        add("a.com", "b.com", "c.com", note="nota ✓", bookmark="green", weight=7, x=1.5, y=-2),
        op(
            "add_links",
            {
                "links": [
                    {"tmp_id": "l1", "source_id": "t0-a.com", "target_id": "t1-b.com"},
                    {
                        "tmp_id": "l2",
                        "source_id": "t1-b.com",
                        "target_id": "t2-c.com",
                        "label": "dns «x»",
                        "direction": "both",
                        "style": "dashed",
                        "thickness": 4,
                        "color": "#ff0000",
                        "properties": {"k": [1, {"n": None}]},
                    },
                ]
            },
        ),
    )
    a = id_map(res["results"][0])["t0-a.com"]
    await post_ok(
        admin,
        gid,
        2,
        op(
            "update_entity",
            {
                "id": a,
                "set": {
                    "overlays": [{"kind": "text", "position": "ne", "value": "!"}],
                    "pinned": True,
                    "display_overrides": {"size": 2},
                    "properties": {"fqdn": "a.com", "extra": "ñ"},
                },
            },
        ),
    )
    full = await state(admin, gid)
    col = await columns(admin, gid)
    assert col["version"] == full["version"] == 3
    assert col["format"] == "columns"
    assert col["entity_fields"] == list(full["entities"][0])
    assert col["link_fields"] == list(full["links"][0])
    # mismo contenido y, en las entidades, mismo orden (por fecha de alta)
    assert rows_to_dicts(col["entity_fields"], col["entities"]) == full["entities"]
    by_id = {lk["id"]: lk for lk in full["links"]}
    got = rows_to_dicts(col["link_fields"], col["links"])
    assert {lk["id"]: lk for lk in got} == by_id and len(got) == len(by_id)


async def test_columns_of_an_empty_graph(admin: Client) -> None:
    _, gid = await new_graph(admin)
    col = await columns(admin, gid)
    assert (col["version"], col["entities"], col["links"]) == (0, [], [])
    assert "id" in col["entity_fields"] and "source_id" in col["link_fields"]


async def test_unknown_format_is_rejected(admin: Client) -> None:
    _, gid = await new_graph(admin)
    for bad in ("rows", "", "COLUMNS", "columns;drop"):
        r = await admin.get(f"/api/graphs/{gid}/state", params={"format": bad})
        assert r.status_code == 422, (bad, r.text)


async def test_columns_follow_the_same_permissions(admin: Client, make_user: MakeClient) -> None:
    _, gid = await new_graph(admin)
    stranger = await make_user("ajena")
    r = await stranger.get(f"/api/graphs/{gid}/state", params={"format": "columns"})
    assert r.status_code == 404
