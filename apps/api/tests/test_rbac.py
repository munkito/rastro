"""Roles globales y por caso (F0-07) y usuarios."""

import asyncio

from tests.conftest import PASSWORD, Client, MakeClient, case_body


async def test_viewer_and_auditor_cannot_create_cases(make_user: MakeClient) -> None:
    for name, role in (("vic", "viewer"), ("aud", "auditor")):
        c = await make_user(name, role)
        assert (await c.post("/api/cases", json=case_body())).status_code == 403


async def test_non_member_gets_404(make_user: MakeClient) -> None:
    owner = await make_user("own")
    other = await make_user("oth")
    cid = (await owner.post("/api/cases", json=case_body())).json()["id"]
    for path in (f"/api/cases/{cid}", f"/api/cases/{cid}/graphs", f"/api/cases/{cid}/members"):
        assert (await other.get(path)).status_code == 404
    assert (await other.get("/api/cases")).json() == []
    assert (await other.get("/api/cases/no-es-uuid")).status_code == 404


async def test_case_roles(admin: Client, make_user: MakeClient) -> None:
    owner = await make_user("own")
    editor = await make_user("edi")
    viewer = await make_user("vie")
    cid = (await owner.post("/api/cases", json=case_body())).json()["id"]
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    await owner.put(f"/api/cases/{cid}/members/{users['edi']}", json={"role": "editor"})
    await owner.put(f"/api/cases/{cid}/members/{users['vie']}", json={"role": "viewer"})

    assert (await editor.post(f"/api/cases/{cid}/graphs", json={"name": "G2"})).status_code == 201
    assert (await viewer.post(f"/api/cases/{cid}/graphs", json={"name": "G3"})).status_code == 403
    assert (await viewer.get(f"/api/cases/{cid}")).json()["my_role"] == "viewer"
    put = await editor.put(f"/api/cases/{cid}/members/{users['vie']}", json={"role": "editor"})
    assert put.status_code == 403
    name = case_body()["name"]
    assert (await editor.delete(f"/api/cases/{cid}", params={"confirm": name})).status_code == 403
    gone = await owner.delete(f"/api/cases/{cid}/members/{users['own']}")
    assert gone.status_code == 409 and gone.json()["detail"] == "last_owner"


async def test_global_viewer_member_editor_still_read_only(
    make_user: MakeClient, admin: Client
) -> None:
    owner = await make_user("own")
    gv = await make_user("gvi", "viewer")
    cid = (await owner.post("/api/cases", json=case_body())).json()["id"]
    uid = (await gv.get("/api/auth/me")).json()["id"]
    await owner.put(f"/api/cases/{cid}/members/{uid}", json={"role": "editor"})
    assert (await gv.post(f"/api/cases/{cid}/graphs", json={"name": "X"})).status_code == 403


async def test_admin_only_users_and_audit(make_user: MakeClient) -> None:
    an = await make_user("ana")
    aud = await make_user("aud", "auditor")
    assert (await an.get("/api/users")).status_code == 403
    assert (await an.get("/api/audit")).status_code == 403
    assert (await aud.get("/api/audit")).status_code == 200


async def test_admin_cannot_demote_self(admin: Client) -> None:
    me = (await admin.get("/api/auth/me")).json()["id"]
    r = await admin.patch(f"/api/users/{me}", json={"role": "analyst"})
    assert r.status_code == 409


async def test_last_admin_protected(admin: Client, make_user: MakeClient) -> None:
    second = await make_user("adm2", "admin")
    root_id = (await admin.get("/api/auth/me")).json()["id"]
    assert (
        await second.patch(f"/api/users/{root_id}", json={"role": "analyst"})
    ).status_code == 200
    me2 = (await second.get("/api/auth/me")).json()["id"]
    assert (await second.patch(f"/api/users/{me2}", json={"role": "viewer"})).status_code == 409


async def test_concurrent_same_username(admin: Client) -> None:
    body = {"username": "dup", "password": PASSWORD, "role": "analyst"}
    results = await asyncio.gather(*(admin.post("/api/users", json=body) for _ in range(10)))
    codes = sorted(r.status_code for r in results)
    assert codes.count(201) == 1 and codes.count(409) == 9


async def test_user_validation(admin: Client) -> None:
    for body in (
        {"username": "AB", "password": PASSWORD, "role": "analyst"},
        {"username": "ok.user", "password": "corta", "role": "analyst"},
        {"username": "ok.user", "password": PASSWORD, "role": "root"},
        {"username": "ok.user", "password": PASSWORD, "role": "analyst", "extra": 1},
    ):
        assert (await admin.post("/api/users", json=body)).status_code == 422


async def test_lookup_user(make_user: MakeClient) -> None:
    an = await make_user("ana")
    vi = await make_user("vic", "viewer")
    r = await an.get("/api/users/lookup", params={"username": "vic"})
    assert r.status_code == 200 and set(r.json()) == {"id", "username"}
    assert (await an.get("/api/users/lookup", params={"username": "nadie"})).status_code == 404
    assert (await vi.get("/api/users/lookup", params={"username": "ana"})).status_code == 403
