"""Casos, grafos y validación (F0-08, F0-09)."""

import pytest

from tests.conftest import Client, MakeClient, case_body


async def test_create_case_creates_owner_and_graph(make_user: MakeClient) -> None:
    c = await make_user("ana")
    r = await c.post("/api/cases", json=case_body())
    assert r.status_code == 201
    case = r.json()
    assert case["my_role"] == "owner" and case["status"] == "open"
    graphs = (await c.get(f"/api/cases/{case['id']}/graphs")).json()
    assert [g["name"] for g in graphs] == ["Grafo 1"]


@pytest.mark.parametrize(
    "over",
    [
        {"purpose": None},
        {"purpose": "corto"},
        {"purpose": "          a"},
        {"legal_basis": "porque_si"},
        {"legal_basis": "legitimate_interest"},
        {"legal_basis": "legitimate_interest", "balancing_text": "x" * 49},
        {"retention_until": "2000-01-01"},
        {"retention_until": "no-fecha"},
        {"name": ""},
        {"name": "x" * 201},
        {"tags": ["t"] * 21},
        {"tags": ["x" * 51]},
        {"extra": True},
    ],
)
async def test_case_validation(make_user: MakeClient, over: dict[str, object]) -> None:
    c = await make_user("ana")
    body = {k: v for k, v in case_body(**over).items() if v is not None}
    assert (await c.post("/api/cases", json=body)).status_code == 422


async def test_retention_today_rejected(make_user: MakeClient) -> None:
    from datetime import date

    c = await make_user("ana")
    r = await c.post("/api/cases", json=case_body(retention_until=date.today().isoformat()))
    assert r.status_code == 422


async def test_legitimate_interest_with_balancing(make_user: MakeClient) -> None:
    c = await make_user("ana")
    body = case_body(legal_basis="legitimate_interest", balancing_text="p" * 50)
    assert (await c.post("/api/cases", json=body)).status_code == 201


async def test_patch_case_revalidates(make_user: MakeClient) -> None:
    c = await make_user("ana")
    cid = (await c.post("/api/cases", json=case_body())).json()["id"]
    bad = await c.patch(f"/api/cases/{cid}", json={"legal_basis": "legitimate_interest"})
    assert bad.status_code == 422
    unknown = await c.patch(f"/api/cases/{cid}", json={"created_by": "x"})
    assert unknown.status_code == 422
    ok = await c.patch(f"/api/cases/{cid}", json={"name": "Nuevo", "status": "closed"})
    assert ok.status_code == 200 and ok.json()["name"] == "Nuevo"


@pytest.mark.parametrize("confirm", ["", "caso de prueba", " Caso de prueba", "otro"])
async def test_delete_requires_exact_name(make_user: MakeClient, confirm: str) -> None:
    c = await make_user("ana")
    cid = (await c.post("/api/cases", json=case_body())).json()["id"]
    r = await c.delete(f"/api/cases/{cid}", params={"confirm": confirm})
    assert r.status_code == 400


async def test_delete_case(make_user: MakeClient) -> None:
    c = await make_user("ana")
    cid = (await c.post("/api/cases", json=case_body())).json()["id"]
    r = await c.delete(f"/api/cases/{cid}", params={"confirm": "Caso de prueba"})
    assert r.status_code == 204
    assert (await c.get(f"/api/cases/{cid}")).status_code == 404


async def test_graph_crud(make_user: MakeClient) -> None:
    c = await make_user("ana")
    cid = (await c.post("/api/cases", json=case_body())).json()["id"]
    g = (await c.post(f"/api/cases/{cid}/graphs", json={"name": "Infra"})).json()
    assert (await c.post(f"/api/cases/{cid}/graphs", json={"name": "Infra"})).status_code == 409
    assert (await c.post(f"/api/cases/{cid}/graphs", json={"name": "  "})).status_code == 422
    r = await c.patch(f"/api/graphs/{g['id']}", json={"name": "Infra 2"})
    assert r.json()["name"] == "Infra 2"
    assert (await c.delete(f"/api/graphs/{g['id']}")).status_code == 204
    assert (await c.delete(f"/api/graphs/{g['id']}")).status_code == 404


async def test_admin_sees_all_cases(admin: Client, make_user: MakeClient) -> None:
    c = await make_user("ana")
    await c.post("/api/cases", json=case_body())
    cases = (await admin.get("/api/cases")).json()
    assert len(cases) == 1 and cases[0]["my_role"] is None
