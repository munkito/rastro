"""Autoría: «cada cambio lleva su autor» (F1-09). ¿Puede un editor falsearla con `restore`? (F1.md §3.1)."""

import pytest
from graph_helpers import add_ents, add_links, delete, ent, id_map, lnk, op, uuid7

FORGED_AT = "2001-01-01T00:00:00.000000+00:00"


def _restore_forged(g, editor, **over):
    """Un editor legítimo envía `restore` con created_by/created_at inventados."""
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    gone = g.one(delete([ids["a"]]))["effects"][0]["before"]
    forged = dict(gone, **over)
    r = editor.api.post(
        g.path + "/ops",
        json={
            "base_version": g.version_now(),
            "ops": [op("restore", {"entities": [forged], "links": []})],
        },
    )
    return gone, r


def test_editor_cannot_forge_entity_created_by_via_restore(g, team):
    ed = team["editor"]
    gone, r = _restore_forged(g, ed, created_by="director.general")
    if r.status_code == 422:
        return  # rechazarlo también es una respuesta correcta
    assert r.status_code == 200, r.text
    e = g.ents()[gone["id"]]
    assert e["created_by"] != "director.general", (
        "un editor pudo atribuir la entidad a otro usuario; el contrato dice que restore conserva "
        "created_by del cuerpo y el requisito F1-09 exige autor verificable"
    )


def test_editor_cannot_forge_created_at_via_restore(g, team):
    gone, r = _restore_forged(g, team["editor"], created_at=FORGED_AT)
    if r.status_code == 200:
        e = g.ents()[gone["id"]]
        assert e["created_at"] in (gone["created_at"],) or e["created_at"] > FORGED_AT, (
            "fecha de creación falsificable"
        )


def test_editor_cannot_restore_entity_that_never_existed_with_arbitrary_author(g, team):
    """Crear 'de la nada' una entidad atribuida a otro usuario, sin que haya habido jamás un delete."""
    ed = team["editor"]
    fake = {
        "id": uuid7(),
        "type_id": "rastro.Domain",
        "value": "inventada.com",
        "created_by": "admin",
        "created_at": FORGED_AT,
    }
    r = ed.api.post(
        g.path + "/ops",
        json={"base_version": 0, "ops": [op("restore", {"entities": [fake], "links": []})]},
    )
    if r.status_code == 200:
        (e,) = g.ents().values()
        assert e["created_by"] == ed.username, (
            f"entidad atribuida a {e['created_by']!r} por un editor"
        )
        assert e["created_at"] != FORGED_AT


def test_restore_updated_at_is_server_time_not_client(g, team):
    gone, r = _restore_forged(g, team["editor"], updated_at=FORGED_AT)
    if r.status_code == 200:
        assert g.ents()[gone["id"]]["updated_at"] > FORGED_AT


def test_restore_value_norm_is_recomputed_not_trusted(g, team):
    # Ajuste explicado: desde F1 v0.3 `restore` toma todo del estado
    # registrado; un `value` distinto del registrado es una falsificación y
    # da 422 `not_restorable`. Si se aceptara (200), value_norm debe salir
    # del servidor, nunca del cliente.
    gone, r = _restore_forged(g, team["editor"], value_norm="otro.com", value="Real.COM.")
    assert r.status_code in (200, 422), r.text
    if r.status_code == 422:
        assert "not_restorable" in r.text
        assert gone["id"] not in g.ents()
        return
    e = g.ents()[gone["id"]]
    assert e["value_norm"] == "real.com" and e["properties"]["fqdn"] == "real.com"


def test_restore_link_cannot_forge_manual_or_count(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"), ent("b", "rastro.Domain", "b.com"))
    lid = id_map(g.one(add_links(lnk("l", ids["a"], ids["b"]))))["l"]
    gone = g.one(delete([], [lid]))["effects"][0]["before"]
    forged = dict(gone, count=999_999, manual=False)
    r = g.post([op("restore", {"entities": [], "links": [forged]})])
    assert r.status_code in (200, 422), r.text
    if r.status_code == 200:
        lk = g.links()[lid]
        assert lk["count"] <= gone["count"], f"count inflado a {lk['count']}"


@pytest.mark.parametrize("bad", ["not-a-date", "", None, 5, "9999-99-99T00:00:00Z", "2001-01-01"])
def test_restore_garbage_created_at_no_500(g, bad):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    gone = g.one(delete([ids["a"]]))["effects"][0]["before"]
    r = g.post([op("restore", {"entities": [dict(gone, created_at=bad)], "links": []})])
    assert r.status_code in (200, 422), (bad, r.status_code, r.text[:200])


@pytest.mark.parametrize("bad", ["x" * 5000, "a\u0000b", 5, [], ""])
def test_restore_garbage_created_by_no_500(g, bad):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com"))
    gone = g.one(delete([ids["a"]]))["effects"][0]["before"]
    r = g.post([op("restore", {"entities": [dict(gone, created_by=bad)], "links": []})])
    assert r.status_code in (200, 422), (bad, r.status_code, r.text[:200])
    if r.status_code == 200:
        assert g.ents()[gone["id"]]["created_by"] in (
            gone["created_by"],
            "",
        )  # nunca basura arbitraria


def test_op_author_is_session_user_not_client_supplied(g, team):
    ed = team["editor"]
    o = add_ents(ent("a", "rastro.Domain", "a.com"))
    for key, val in (("author", "admin"), ("author_kind", "transform")):
        r = ed.api.post(g.path + "/ops", json={"base_version": 0, "ops": [dict(o, **{key: val})]})
        assert r.status_code == 422, (key, r.status_code, r.text[:200])
    assert g.version_now() == 0
    r = ed.api.post(g.path + "/ops", json={"base_version": 0, "author": "admin", "ops": [o]})
    assert r.status_code == 422
    r = ed.api.post(
        g.path + "/ops",
        json={"base_version": 0, "ops": [o]},
        headers={"X-Forwarded-User": "admin", "X-Author": "admin"},
    )
    assert r.status_code == 200
    (c,) = g.committed(0)[0]
    assert c["author"] == ed.username and c["author_kind"] == "user"


@pytest.mark.parametrize(
    "field", ["created_by", "created_at", "updated_at", "value_norm", "id", "provenance", "author"]
)
def test_add_entities_rejects_server_owned_fields(g, field):
    val = {
        "created_by": "admin",
        "created_at": FORGED_AT,
        "updated_at": FORGED_AT,
        "value_norm": "x",
        "id": uuid7(),
        "provenance": [{"id": uuid7()}],
        "author": "admin",
    }[field]
    r = g.post([add_ents(ent("a", "rastro.Domain", "a.com", **{field: val}))])
    if r.status_code == 200:
        (e,) = g.ents().values()
        assert e["created_by"] != "admin"
        assert e["created_at"] != FORGED_AT and e["id"] != val and e["provenance"] == []
    else:
        assert r.status_code == 422


def test_created_by_is_the_real_creator_for_each_editor(g, team, analyst):
    g.add(ent("a", "rastro.Domain", "a.com"))
    team["editor"].api.post(
        g.path + "/ops",
        json={"base_version": 1, "ops": [add_ents(ent("b", "rastro.Domain", "b.com"))]},
    )
    by = {e["value"]: e["created_by"] for e in g.ents().values()}
    assert by == {"a.com": analyst.username, "b.com": team["editor"].username}
    authors = [o["author"] for o in g.committed(0)[0]]
    assert authors == [analyst.username, team["editor"].username]


def test_merge_note_credits_the_incoming_author(g, team, analyst):
    ids, _ = g.add(ent("a", "rastro.Domain", "a.com", note="inicial"))
    team["editor"].api.post(
        g.path + "/ops",
        json={
            "base_version": 1,
            "ops": [add_ents(ent("b", "rastro.Domain", "a.com", note="aporte"))],
        },
    )
    note = g.ents()[ids["a"]]["note"]
    assert "aporte" in note and team["editor"].username in note


def test_op_log_is_append_only_no_route_to_edit_or_delete(g):
    g.add(ent("a", "rastro.Domain", "a.com"))
    for m in ("PUT", "PATCH", "DELETE"):
        for path in (g.path + "/ops", g.path + "/ops/1", g.path + "/ops/" + uuid7()):
            r = g.api.request(m, path, json={})
            assert r.status_code in (404, 405), (m, path, r.status_code)
    assert len(g.committed(0)[0]) == 1
