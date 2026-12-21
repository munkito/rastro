"""E2 (F7): listado de casos y ficha de transform sacados de los routers."""

from rastro_api.core.cases.listing import list_cases
from rastro_api.core.transforms.listing import list_transforms, spec_out, transform_card
from tests.conftest import MakeClient
from tests.svc_support import seed_case, session, user_named


async def test_list_cases_membership_and_role(make_user: MakeClient) -> None:
    a = await make_user("ana")
    b = await make_user("beto")
    await seed_case(a, "De Ana", ["x"])
    await seed_case(b, "De Beto", ["y"])
    async with session() as db:
        rows = await list_cases(db, await user_named(db, "ana"))
        admin_rows = await list_cases(db, await user_named(db, "root"))
    assert [(c.name, r) for c, r in rows] == [("De Ana", "owner")]
    assert {c.name for c, _ in admin_rows} == {"De Ana", "De Beto"}
    assert all(r is None for _, r in admin_rows)


async def test_list_cases_status_filter_and_paging(make_user: MakeClient) -> None:
    c = await make_user("ana")
    ids = [(await seed_case(c, f"C{i}", ["x"]))[0] for i in range(3)]
    await c.patch(f"/api/cases/{ids[0]}", json={"status": "closed"})
    async with session() as db:
        me = await user_named(db, "ana")
        opened = await list_cases(db, me, status="open")
        closed = await list_cases(db, me, status="closed")
        every = await list_cases(db, me, status="all")
        page = await list_cases(db, me, limit=1, offset=1)
    assert len(opened) == 2 and [c.name for c, _ in closed] == ["C0"]
    assert len(every) == 3 and len(page) == 1
    assert [c.name for c, _ in every] == ["C2", "C1", "C0"]  # más nuevo primero


async def test_transform_card_and_listing(make_user: MakeClient, anon: object) -> None:
    from rastro_api.main import app

    await make_user("ana")
    reg = app.state.transforms
    spec = reg.all()[0]
    async with session() as db:
        me = await user_named(db, "ana")
        card = await transform_card(db, app.state.redis, me, spec, ["x"], accepted=False)
        listed = await list_transforms(db, app.state.redis, me, reg, [])
    assert card["id"] == spec.id and card["applies_to"] == ["x"]
    assert card["quota"]["used"] is not None and "daily" in card["quota"]
    assert {k: v for k, v in card.items() if k != "quota"} == spec_out(spec, ["x"], False)
    assert any(item["id"] == spec.id for item in listed)
    assert all("quota" in item for item in listed)
