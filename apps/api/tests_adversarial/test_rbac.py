"""RBAC por caso y global sobre casos, grafos y miembros (F0-07, F0-08, F0-09)."""

import uuid

import pytest
from helpers import Api, add_member, case_payload, no_server_error, rand_name

RANDOM_UUID = lambda: str(uuid.uuid4())  # noqa: E731


def test_viewer_and_auditor_cannot_create_cases(viewer, auditor):
    """F0-07: viewer y auditor reciben 403 al crear casos; y no queda caso creado."""
    for ctx in (viewer, auditor):
        name = rand_name("nocase")
        r = ctx.api.post("/api/cases", json=case_payload(name=name))
        assert r.status_code == 403, (ctx.role, r.status_code)
        assert all(c["name"] != name for c in ctx.api.get("/api/cases").json())


def test_anonymous_gets_401_everywhere(analyst, make_case):
    """F0-07: sin sesión, 401 en lecturas y escrituras de casos, grafos, miembros y auditoría."""
    case = make_case(analyst)
    cid = case["id"]
    a = Api()
    for m, p in [
        ("GET", "/api/cases"),
        ("GET", f"/api/cases/{cid}"),
        ("GET", f"/api/cases/{cid}/members"),
        ("GET", f"/api/cases/{cid}/graphs"),
        ("GET", "/api/audit"),
        ("POST", "/api/cases"),
        ("PATCH", f"/api/cases/{cid}"),
        ("DELETE", f"/api/cases/{cid}?confirm={case['name']}"),
        ("PUT", f"/api/cases/{cid}/members/{analyst.id}"),
    ]:
        r = a.request(m, p, json={} if m in ("POST", "PATCH", "PUT") else None)
        assert r.status_code == 401, (m, p, r.status_code)


def test_non_member_gets_404_not_403_on_everything(analyst, analyst2, make_case):
    """F0-07: un analista ajeno ve 404 (nunca 403) al acceder por id al caso, sus grafos y sus miembros."""
    case = make_case(analyst)
    cid = case["id"]
    gid = analyst.api.get(f"/api/cases/{cid}/graphs").json()[0]["id"]
    b = analyst2.api
    reqs = [
        ("GET", f"/api/cases/{cid}", None),
        ("PATCH", f"/api/cases/{cid}", {"name": "pwned"}),
        ("DELETE", f"/api/cases/{cid}?confirm={case['name']}", None),
        ("GET", f"/api/cases/{cid}/members", None),
        ("PUT", f"/api/cases/{cid}/members/{analyst2.id}", {"role": "owner"}),
        ("DELETE", f"/api/cases/{cid}/members/{analyst.id}", None),
        ("GET", f"/api/cases/{cid}/graphs", None),
        ("POST", f"/api/cases/{cid}/graphs", {"name": "intruso"}),
        ("PATCH", f"/api/graphs/{gid}", {"name": "pwned"}),
        ("DELETE", f"/api/graphs/{gid}", None),
    ]
    for m, p, body in reqs:
        r = b.request(m, p, **({"json": body} if body else {}))
        assert r.status_code == 404, (m, p, r.status_code)
    # lo que existe y lo que no son indistinguibles
    ghost = b.get(f"/api/cases/{RANDOM_UUID()}")
    real = b.get(f"/api/cases/{cid}")
    assert ghost.status_code == real.status_code == 404 and ghost.json() == real.json()
    # nada cambió
    assert all(c["id"] != cid for c in b.get("/api/cases").json())
    got = analyst.api.get(f"/api/cases/{cid}").json()
    assert got["name"] == case["name"]
    assert [m["user_id"] for m in analyst.api.get(f"/api/cases/{cid}/members").json()] == [
        analyst.id
    ]
    assert len(analyst.api.get(f"/api/cases/{cid}/graphs").json()) == 1


def test_auditor_and_viewer_non_members_do_not_see_cases(analyst, viewer, auditor, make_case):
    """F0-07: auditor y viewer sin pertenencia no ven casos ajenos; el auditor solo lee auditoría."""
    case = make_case(analyst)
    for ctx in (viewer, auditor):
        assert ctx.api.get(f"/api/cases/{case['id']}").status_code == 404
        assert all(c["id"] != case["id"] for c in ctx.api.get("/api/cases").json())
    assert auditor.api.get("/api/audit").status_code == 200


def test_admin_sees_every_case(admin, analyst, make_case):
    """F0-07: el admin ve y gestiona cualquier caso aunque no sea miembro."""
    case = make_case(analyst)
    r = admin.get(f"/api/cases/{case['id']}")
    assert r.status_code == 200
    assert case["id"] in [c["id"] for c in admin.get("/api/cases").json()]
    assert admin.get(f"/api/cases/{case['id']}/members").status_code == 200


@pytest.mark.parametrize(
    "bad_id",
    [
        "no-es-uuid",
        "1",
        "0" * 36,
        "1' OR '1'='1",
        "%00",
        "..%2f..%2fetc",
        "a" * 5000,
        "00000000-0000-0000-0000-000000000000",
        "ffffffff-ffff-ffff-ffff-ffffffffffff",
        str(uuid.uuid4()).upper(),
    ],
)
def test_bad_or_unknown_case_ids(analyst, bad_id):
    """RNF-01: ids no UUID o inexistentes dan 404/422 en todas las rutas, sin 500 ni internals."""
    for m, p, body in [
        ("GET", f"/api/cases/{bad_id}", None),
        ("PATCH", f"/api/cases/{bad_id}", {"name": "x"}),
        ("DELETE", f"/api/cases/{bad_id}?confirm=x", None),
        ("GET", f"/api/cases/{bad_id}/members", None),
        ("GET", f"/api/cases/{bad_id}/graphs", None),
        ("POST", f"/api/cases/{bad_id}/graphs", {"name": "x"}),
        ("PATCH", f"/api/graphs/{bad_id}", {"name": "x"}),
        ("DELETE", f"/api/graphs/{bad_id}", None),
        ("PUT", f"/api/cases/{bad_id}/members/{bad_id}", {"role": "viewer"}),
    ]:
        r = analyst.api.request(m, p, **({"json": body} if body else {}))
        assert r.status_code in (404, 422), (m, bad_id[:20], r.status_code)
        no_server_error(r)


def test_member_endpoint_validation(analyst, analyst2, make_case):
    """F0-07: roles de miembro inválidos, usuarios inexistentes y cuerpos raros no dan 500 ni crean miembros."""
    case = make_case(analyst)
    base = f"/api/cases/{case['id']}/members"
    for role in ("god", "OWNER", "admin", "", None, 1, ["owner"]):
        assert analyst.api.put(f"{base}/{analyst2.id}", json={"role": role}).status_code == 422, (
            role
        )
    assert analyst.api.put(f"{base}/{analyst2.id}", json={}).status_code == 422
    for uid in (RANDOM_UUID(), "no-uuid", "' OR 1=1--"):
        r = analyst.api.put(f"{base}/{uid}", json={"role": "viewer"})
        assert r.status_code in (404, 422), (uid, r.status_code)
        no_server_error(r)
    assert [m["user_id"] for m in analyst.api.get(base).json()] == [analyst.id]


def test_creator_is_owner_and_has_default_graph(analyst, make_case):
    """F0-08/F0-09: el creador es owner, my_role=owner y existe «Grafo 1»."""
    case = make_case(analyst)
    assert case["my_role"] == "owner" and case["created_by"] == analyst.id
    gs = analyst.api.get(f"/api/cases/{case['id']}/graphs").json()
    assert [g["name"] for g in gs] == ["Grafo 1"]
    ms = analyst.api.get(f"/api/cases/{case['id']}/members").json()
    assert ms == [{"user_id": analyst.id, "username": analyst.username, "role": "owner"}]


MODIFY = [
    ("viewer", "owner", False),
    ("auditor", "owner", False),
    ("viewer", "editor", False),
    ("auditor", "editor", False),
    ("analyst", "viewer", False),
    ("analyst", "editor", True),
    ("analyst", "owner", True),
]


@pytest.mark.parametrize("glob,member,allowed", MODIFY)
def test_modify_matrix_global_and_case_roles(
    admin, analyst, make_user, make_case, glob, member, allowed
):
    """F0-07: modificar caso/grafos exige miembro owner|editor y rol global que no sea viewer/auditor."""
    u = make_user(glob)
    case = make_case(analyst)
    add_member(analyst.api, case["id"], u.id, member)
    cid = case["id"]
    gid = analyst.api.get(f"/api/cases/{cid}/graphs").json()[0]["id"]
    assert u.api.get(f"/api/cases/{cid}").status_code == 200  # ver siempre se puede
    assert u.api.get(f"/api/cases/{cid}/graphs").status_code == 200
    ok = {True: 200, False: 403}[allowed]
    assert u.api.patch(f"/api/cases/{cid}", json={"description": "x"}).status_code == ok
    assert u.api.patch(f"/api/graphs/{gid}", json={"name": "renombrado"}).status_code == ok
    r = u.api.post(f"/api/cases/{cid}/graphs", json={"name": "nuevo"})
    assert r.status_code == (201 if allowed else 403)
    assert u.api.delete(f"/api/graphs/{gid}").status_code == (204 if allowed else 403)
    after = admin.get(f"/api/cases/{cid}").json()
    assert (after["description"] == "x") == allowed


def test_editor_cannot_delete_case_or_manage_members(analyst, analyst2, make_user, make_case):
    """F0-07: un editor no borra el caso (403) ni cambia/quita miembros (403)."""
    case = make_case(analyst)
    cid = case["id"]
    add_member(analyst.api, cid, analyst2.id, "editor")
    e = analyst2.api
    assert e.delete(f"/api/cases/{cid}", params={"confirm": case["name"]}).status_code == 403
    assert (
        e.put(f"/api/cases/{cid}/members/{analyst2.id}", json={"role": "owner"}).status_code == 403
    )
    assert (
        e.put(f"/api/cases/{cid}/members/{analyst.id}", json={"role": "viewer"}).status_code == 403
    )
    assert e.delete(f"/api/cases/{cid}/members/{analyst.id}").status_code == 403
    assert e.get(f"/api/cases/{cid}/members").status_code == 200
    roles = {m["user_id"]: m["role"] for m in analyst.api.get(f"/api/cases/{cid}/members").json()}
    assert roles == {analyst.id: "owner", analyst2.id: "editor"}
    assert analyst.api.get(f"/api/cases/{cid}").status_code == 200


def test_viewer_member_cannot_delete_or_manage(analyst, analyst2, make_case):
    """F0-07: un miembro viewer no borra el caso ni gestiona miembros."""
    case = make_case(analyst)
    cid = case["id"]
    add_member(analyst.api, cid, analyst2.id, "viewer")
    assert (
        analyst2.api.delete(f"/api/cases/{cid}", params={"confirm": case["name"]}).status_code
        == 403
    )
    assert (
        analyst2.api.put(
            f"/api/cases/{cid}/members/{analyst2.id}", json={"role": "owner"}
        ).status_code
        == 403
    )


def test_removed_member_loses_access_immediately(analyst, analyst2, make_case):
    """F0-07: al quitar a un miembro, su sesión ya no ve el caso (404) y desaparece del listado."""
    case = make_case(analyst)
    cid = case["id"]
    add_member(analyst.api, cid, analyst2.id, "editor")
    assert analyst2.api.get(f"/api/cases/{cid}").status_code == 200
    assert analyst.api.delete(f"/api/cases/{cid}/members/{analyst2.id}").status_code == 204
    assert analyst2.api.get(f"/api/cases/{cid}").status_code == 404
    assert analyst2.api.patch(f"/api/cases/{cid}", json={"name": "x"}).status_code == 404
    assert all(c["id"] != cid for c in analyst2.api.get("/api/cases").json())


def test_last_owner_cannot_be_removed_or_demoted(analyst, analyst2, make_case):
    """F0-07: quitar (409 last_owner) o degradar al último owner deja el caso sin dueño: no se permite."""
    case = make_case(analyst)
    cid = case["id"]
    r = analyst.api.delete(f"/api/cases/{cid}/members/{analyst.id}")
    assert r.status_code == 409 and r.json()["detail"] == "last_owner"
    r = analyst.api.put(f"/api/cases/{cid}/members/{analyst.id}", json={"role": "viewer"})
    assert r.status_code == 409, (
        "degradar al único owner debería ser 409 (estado imposible: caso sin owner)"
    )
    assert analyst.api.get(f"/api/cases/{cid}/members").json()[0]["role"] == "owner"
    add_member(analyst.api, cid, analyst2.id, "owner")
    assert analyst.api.delete(f"/api/cases/{cid}/members/{analyst.id}").status_code == 204
    assert analyst2.api.delete(f"/api/cases/{cid}/members/{analyst2.id}").status_code == 409


def test_remove_nonmember_is_404(analyst, analyst2, make_case):
    """F0-07: quitar a quien no es miembro da 404 (o 204 idempotente), nunca 500."""
    case = make_case(analyst)
    r = analyst.api.delete(f"/api/cases/{case['id']}/members/{analyst2.id}")
    assert r.status_code in (404, 204)
    no_server_error(r)


def test_member_added_twice_is_upsert_not_duplicate(analyst, analyst2, make_case):
    """F0-07: PUT repetido cambia el rol y no duplica la fila."""
    case = make_case(analyst)
    cid = case["id"]
    add_member(analyst.api, cid, analyst2.id, "viewer")
    add_member(analyst.api, cid, analyst2.id, "editor")
    ms = analyst.api.get(f"/api/cases/{cid}/members").json()
    assert sorted((m["user_id"], m["role"]) for m in ms) == sorted(
        [(analyst.id, "owner"), (analyst2.id, "editor")]
    )


def test_graph_crud_and_validation(analyst, make_case):
    """F0-09: crear, renombrar y borrar grafos; nombres inválidos dan 422."""
    case = make_case(analyst)
    cid = case["id"]
    r = analyst.api.post(f"/api/cases/{cid}/graphs", json={"name": "Segundo"})
    assert r.status_code == 201
    g = r.json()
    assert g["case_id"] == cid and g["name"] == "Segundo"
    for bad in (None, "", 123, ["a"], {}):
        assert (
            analyst.api.post(f"/api/cases/{cid}/graphs", json={"name": bad}).status_code == 422
        ), bad
        assert analyst.api.patch(f"/api/graphs/{g['id']}", json={"name": bad}).status_code == 422, (
            bad
        )
    assert analyst.api.post(f"/api/cases/{cid}/graphs", json={}).status_code == 422
    r = analyst.api.post(f"/api/cases/{cid}/graphs", json={"name": "x\u0000y"})
    assert r.status_code in (201, 422)
    no_server_error(r)
    r = analyst.api.patch(f"/api/graphs/{g['id']}", json={"name": "Renombrado ñ 日本"})
    assert r.status_code == 200 and r.json()["name"] == "Renombrado ñ 日本"
    assert analyst.api.delete(f"/api/graphs/{g['id']}").status_code == 204
    assert analyst.api.delete(f"/api/graphs/{g['id']}").status_code == 404
    assert analyst.api.patch(f"/api/graphs/{g['id']}", json={"name": "fantasma"}).status_code == 404


def test_graph_of_one_case_not_reachable_through_another(analyst, analyst2, make_case):
    """F0-07: IDOR: un miembro de su caso B no puede tocar grafos del caso A de otro por id."""
    a = make_case(analyst)
    b = make_case(analyst2)
    gid_a = analyst.api.get(f"/api/cases/{a['id']}/graphs").json()[0]["id"]
    assert analyst2.api.patch(f"/api/graphs/{gid_a}", json={"name": "idor"}).status_code == 404
    assert analyst2.api.delete(f"/api/graphs/{gid_a}").status_code == 404
    names = [g["name"] for g in analyst.api.get(f"/api/cases/{a['id']}/graphs").json()]
    assert names == ["Grafo 1"]
    assert analyst2.api.get(f"/api/cases/{b['id']}").status_code == 200
