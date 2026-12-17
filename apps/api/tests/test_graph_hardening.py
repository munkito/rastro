"""Fallos de las pruebas adversariales de F1: JSON anidado, enteros, tipos estrictos, colores,
nombres de propiedad, límite de operaciones y autoría de `restore` (F1.md §2, §3, F1-09)."""

import uuid
from typing import Any

import pytest

from tests.conftest import Client
from tests.graph_api_helpers import add, id_map, new_graph, op, post, post_ok, state


def _detail(r: Any) -> dict[str, Any]:
    d: dict[str, Any] = r.json()["detail"][0]
    return d


# --- 1. JSON muy anidado ---------------------------------------------------------------------


@pytest.mark.parametrize("raw", [b"[" * 100_000, b'{"a":' * 50_000, b"[" * 33 + b"]" * 33])
async def test_deep_ops_body_is_422_json_too_deep(admin: Client, raw: bytes) -> None:
    _, gid = await new_graph(admin)
    r = await admin.post(
        f"/api/graphs/{gid}/ops", content=raw, headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 422, r.text
    assert _detail(r) == {
        "loc": ["body"],
        "msg": "El JSON tiene más de 32 niveles de anidamiento",
        "type": "json_too_deep",
    }


async def test_deep_body_on_other_json_routes(admin: Client) -> None:
    """Todas las rutas JSON pasan por el mismo límite (middleware), no solo POST /ops."""
    for path in ("/api/cases", "/api/auth/login", "/api/users"):
        r = await admin.post(path, content=b"[" * 100_000)
        assert r.status_code == 422, (path, r.status_code, r.text[:200])
        assert _detail(r)["type"] == "json_too_deep"


async def test_brackets_inside_strings_do_not_count(admin: Client) -> None:
    _, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add("a.com", note="[" * 1000 + "{" * 1000))


@pytest.mark.parametrize("field", ["properties", "display_overrides"])
async def test_property_values_deeper_than_8_are_rejected(admin: Client, field: str) -> None:
    _, gid = await new_graph(admin)
    deep: Any = 1
    for _ in range(8):
        deep = [deep]
    ok = await post_ok(admin, gid, 0, add("a.com", type_id="rastro.Unknown"))
    eid = id_map(ok["results"][0])["t0-a.com"]
    await post_ok(admin, gid, 1, op("update_entity", {"id": eid, "set": {field: {"k": deep}}}))
    r = await post(admin, gid, 2, op("update_entity", {"id": eid, "set": {field: {"k": [deep]}}}))
    assert r.status_code == 422, r.text
    assert _detail(r)["type"] == "json_too_deep"
    assert _detail(r)["loc"][-1] == field


# --- 2. Enteros que llegan a SQL -------------------------------------------------------------


@pytest.mark.parametrize("since", [2**63, 2**70, -1])
async def test_ops_since_out_of_bigint_is_422(admin: Client, since: int) -> None:
    _, gid = await new_graph(admin)
    r = await admin.get(f"/api/graphs/{gid}/ops", params={"since": since})
    assert r.status_code == 422, r.text


async def test_ops_since_max_bigint_is_ok(admin: Client) -> None:
    _, gid = await new_graph(admin)
    r = await admin.get(f"/api/graphs/{gid}/ops", params={"since": 2**63 - 1})
    assert r.status_code == 200 and r.json()["ops"] == []


async def test_base_version_out_of_bigint_is_422(admin: Client) -> None:
    _, gid = await new_graph(admin)
    r = await post(admin, gid, 2**63, add("a.com"))
    assert r.status_code == 422 and _detail(r)["loc"] == ["base_version"]


# --- 4. Tipos estrictos, 5. colores, 6. nombres de propiedad ---------------------------------


@pytest.mark.parametrize(
    ("extra", "where"),
    [({"weight": "5"}, "weight"), ({"weight": True}, "weight"), ({"x": "1"}, "x")],
)
async def test_no_lax_conversion_in_add(admin: Client, extra: dict[str, Any], where: str) -> None:
    _, gid = await new_graph(admin)
    r = await post(admin, gid, 0, add("a.com", **extra))
    assert r.status_code == 422, r.text
    assert _detail(r)["loc"][-1] == where


async def test_coordinates_accept_int_and_float(admin: Client) -> None:
    _, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add("a.com", x=1, y=2.5))
    [e] = (await state(admin, gid))["entities"]
    assert (e["x"], e["y"]) == (1.0, 2.5)


async def _two(admin: Client) -> tuple[str, str, str]:
    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("a.com", "b.com"))
    ids = id_map(res["results"][0])
    return gid, ids["t0-a.com"], ids["t1-b.com"]


def _link(a: str, b: str, **extra: Any) -> dict[str, Any]:
    return op("add_links", {"links": [{"tmp_id": "l", "source_id": a, "target_id": b, **extra}]})


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("thickness", "3"),
        ("thickness", True),
        ("color", "#12345"),
        ("color", "#1234567"),
        ("color", "#fff\n"),
    ],
)
async def test_link_fields_are_strict(admin: Client, field: str, bad: Any) -> None:
    gid, a, b = await _two(admin)
    r = await post(admin, gid, 1, _link(a, b, **{field: bad}))
    assert r.status_code == 422, (field, bad, r.text)


@pytest.mark.parametrize("color", ["#fff", "#ffff", "#ffffff", "#ffffffff"])
async def test_link_color_lengths_ok(admin: Client, color: str) -> None:
    gid, a, b = await _two(admin)
    await post_ok(admin, gid, 1, _link(a, b, color=color))


async def test_pinned_must_be_bool(admin: Client) -> None:
    gid, a, _ = await _two(admin)
    for bad in ("yes", 1, "true"):
        r = await post(admin, gid, 1, op("update_entity", {"id": a, "set": {"pinned": bad}}))
        assert r.status_code == 422, (bad, r.text)


async def test_property_name_with_trailing_newline_is_rejected(admin: Client) -> None:
    _, gid = await new_graph(admin)
    r = await post(admin, gid, 0, add("v", type_id="rastro.Unknown", properties={"a\n": 1}))
    assert r.status_code == 422 and _detail(r)["type"] == "invalid_property"


async def test_catalog_validation_rejects_trailing_newline(admin: Client) -> None:
    _, gid = await new_graph(admin)
    props = {"mac_address": "00:11:22:33:44:55\n"}
    r = await post(admin, gid, 0, add("router", type_id="rastro.Device", properties=props))
    assert r.status_code == 422 and _detail(r)["type"] == "invalid_property"


# --- 7. Más de 5.000 operaciones -------------------------------------------------------------


async def test_5001_ops_is_422_too_long(admin: Client) -> None:
    _, gid = await new_graph(admin)
    ops = [op("move", {"positions": []}) for _ in range(5001)]
    r = await post(admin, gid, 0, *ops)
    assert r.status_code == 422, r.text
    assert (_detail(r)["loc"], _detail(r)["type"]) == (["ops"], "too_long")


# --- 3. Autoría en restore -------------------------------------------------------------------


async def _deleted(admin: Client) -> tuple[str, dict[str, Any]]:
    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("a.com"))
    eid = id_map(res["results"][0])["t0-a.com"]
    gone = await post_ok(admin, gid, 1, op("delete", {"entity_ids": [eid], "link_ids": []}))
    return gid, gone["results"][0]["effects"][0]["before"]


def _restore(entities: list[Any] = (), links: list[Any] = ()) -> dict[str, Any]:  # type: ignore[assignment]
    return op("restore", {"entities": list(entities), "links": list(links)})


@pytest.mark.parametrize(
    "forged",
    [
        {"created_by": "director.general"},
        {"created_at": "2001-01-01T00:00:00+00:00"},
        {"value": "Real.COM."},
        {"type_id": "rastro.Unknown"},
    ],
)
async def test_restore_rejects_forged_entity_fields(admin: Client, forged: dict[str, Any]) -> None:
    gid, before = await _deleted(admin)
    r = await post(admin, gid, 2, _restore([{**before, **forged}]))
    assert r.status_code == 422, r.text
    assert _detail(r)["type"] == "not_restorable"
    assert _detail(r)["loc"] == ["ops", 0, "payload", "entities", 0, "id"]


async def test_restore_of_an_id_that_never_existed_is_not_restorable(admin: Client) -> None:
    _, gid = await new_graph(admin)
    ghost = {"id": str(uuid.uuid4()), "type_id": "rastro.Domain", "value": "inventada.com"}
    r = await post(admin, gid, 0, _restore([ghost]))
    assert r.status_code == 422 and _detail(r)["type"] == "not_restorable"


async def test_restore_takes_author_from_the_log(admin: Client) -> None:
    gid, before = await _deleted(admin)
    sent = {**before, "updated_at": "2001-01-01T00:00:00+00:00", "value_norm": "x"}
    await post_ok(admin, gid, 2, _restore([sent]))
    [e] = (await state(admin, gid))["entities"]
    assert (e["created_by"], e["created_at"]) == (before["created_by"], before["created_at"])
    assert e["updated_at"] > before["updated_at"] and e["value_norm"] == "a.com"


async def test_restore_link_rejects_forged_count_and_manual(admin: Client) -> None:
    gid, a, b = await _two(admin)
    lid = id_map((await post_ok(admin, gid, 1, _link(a, b)))["results"][0])["l"]
    gone = await post_ok(admin, gid, 2, op("delete", {"entity_ids": [], "link_ids": [lid]}))
    before = gone["results"][0]["effects"][0]["before"]
    for forged in ({"count": 999_999}, {"manual": False}):
        r = await post(admin, gid, 3, _restore(links=[{**before, **forged}]))
        assert r.status_code == 422 and _detail(r)["type"] == "not_restorable"
    await post_ok(admin, gid, 3, _restore(links=[before]))


async def test_undo_of_a_count_increment_restores_the_earlier_count(admin: Client) -> None:
    """Como el cliente web: `link_upsert` con otro `count` → `delete` + `restore` del `before`."""
    gid, a, b = await _two(admin)
    await post_ok(admin, gid, 1, _link(a, b))
    res = await post_ok(admin, gid, 2, _link(a, b))
    [fx] = [f for f in res["results"][0]["effects"] if f["kind"] == "link_upsert"]
    assert (fx["before"]["count"], fx["link"]["count"]) == (1, 2)
    lid = fx["link"]["id"]
    await post_ok(
        admin,
        gid,
        3,
        op("delete", {"entity_ids": [], "link_ids": [lid]}),
        _restore(links=[fx["before"]]),
    )
    [lk] = (await state(admin, gid))["links"]
    assert lk["count"] == 1 and lk["id"] == lid


ENTITY_SET = (
    "value",
    "type_id",
    "properties",
    "display_overrides",
    "weight",
    "bookmark",
    "note",
    "overlays",
    "pinned",
)
LINK_SET = ("label", "direction", "style", "thickness", "color", "properties")


def _invert(effects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Copia de `apps/web/src/features/graph/sync/invert.ts` (lo que envía el cliente)."""
    del_e: list[str] = []
    del_l: list[str] = []
    res_e: list[Any] = []
    res_l: list[Any] = []
    updates: list[dict[str, Any]] = []
    for f in reversed(effects):
        before = f.get("before")
        if f["kind"] == "entity_upsert":
            if before is None:
                del_e.append(f["entity"]["id"])
            else:
                updates.append(
                    op(
                        "update_entity",
                        {"id": before["id"], "set": {k: before[k] for k in ENTITY_SET}},
                    )
                )
        elif f["kind"] == "entity_delete":
            res_e.append(before)
        elif f["kind"] == "link_upsert":
            lk = f["link"]
            if before is None:
                del_l.append(lk["id"])
            elif all(before[k] == lk[k] for k in ("source_id", "target_id", "count")):
                updates.append(
                    op("update_link", {"id": before["id"], "set": {k: before[k] for k in LINK_SET}})
                )
            else:
                del_l.append(lk["id"])
                res_l.append(before)
        elif f["kind"] == "link_delete":
            res_l.append(before)
    ops = [op("delete", {"entity_ids": del_e, "link_ids": del_l})] if del_e or del_l else []
    ops += updates
    if res_e or res_l:
        ops.append(_restore(res_e, res_l))
    return ops


def _comparable(st: dict[str, Any]) -> tuple[Any, Any]:
    ents = sorted(({**e, "updated_at": None} for e in st["entities"]), key=lambda e: e["id"])
    return ents, sorted(st["links"], key=lambda lk: lk["id"])


async def test_web_client_undo_of_a_merge_with_links_still_works(admin: Client) -> None:
    """Deshacer una fusión por `update_entity` (enlaces reasignados, duplicados y `count`
    sumado) con las operaciones que genera el cliente web, que envían el `before` completo."""
    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("a.com", "b.com", "c.com", "d.com"))
    ids = id_map(res["results"][0])
    a, b, c, d = (ids[f"t{i}-{n}.com"] for i, n in enumerate("abcd"))
    links = [(a, c, ""), (b, c, ""), (b, d, "x")]
    await post_ok(
        admin,
        gid,
        1,
        op(
            "add_links",
            {
                "links": [
                    {"tmp_id": f"l{i}", "source_id": s, "target_id": t, "label": lb}
                    for i, (s, t, lb) in enumerate(links)
                ]
            },
        ),
    )
    before = await state(admin, gid)
    merged = await post_ok(admin, gid, 2, op("update_entity", {"id": b, "set": {"value": "a.com"}}))
    effects = merged["results"][0]["effects"]
    assert {f["kind"] for f in effects} >= {"entity_delete", "link_delete", "link_upsert"}
    await post_ok(admin, gid, 3, *_invert(effects))
    after = await state(admin, gid)
    assert _comparable(after) == _comparable(before)
