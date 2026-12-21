"""API de definiciones de machines (F5-05; docs/api/F5.md §1): CRUD, RBAC, versión y tope."""

import asyncio
from typing import Any

import pytest
from sqlalchemy import text

from rastro_api.core.machines import definitions
from rastro_api.core.machines.registry import MachineRegistry
from rastro_api.db.base import get_engine
from tests.conftest import AuditReader, Client, MakeClient
from tests.graph_api_helpers import new_graph
from tests.machine_fixtures import (
    CUSTOM_YAML,
    PACKAGE_YAML,
    analyst_client,
    custom_yaml,
    demo_machines,
)

pytestmark = pytest.mark.usefixtures("demo_machines")
__all__ = ["analyst_client", "demo_machines"]


async def create(client: Client, yaml: str = CUSTOM_YAML) -> dict[str, Any]:
    r = await client.post("/api/machines", json={"yaml": yaml})
    assert r.status_code == 201, r.text
    body: dict[str, Any] = r.json()
    return body


async def test_list_shows_package_machines_then_custom_ones(analyst_client: Client) -> None:
    mine = await create(analyst_client)
    r = await analyst_client.get("/api/machines")
    assert r.status_code == 200
    refs = [m["ref"] for m in r.json()]
    assert refs == ["demo.footprint", mine["ref"]]
    pkg = r.json()[0]
    assert pkg["source"] == "package" and pkg["package"] == "demo"
    assert pkg["editable"] is False and pkg["version"] is None and pkg["available"] is True
    assert pkg["inputs"] == ["rastro.DNSName"] and pkg["steps"] == 3
    page = await analyst_client.get("/api/machines", params={"limit": 1, "offset": 1})
    assert [m["ref"] for m in page.json()] == [mine["ref"]]


async def test_get_package_machine_detail(analyst_client: Client) -> None:
    r = await analyst_client.get("/api/machines/demo.footprint")
    assert r.status_code == 200
    body = r.json()
    assert body["yaml"] == PACKAGE_YAML and body["problems"] == []
    # E7: la definición ya interpretada y los transforms que usa
    assert isinstance(body["definition"], dict) and body["definition"]["steps"]
    assert isinstance(body["transforms"], list) and body["transforms"]
    assert (await analyst_client.get("/api/machines/demo.nope")).status_code == 404
    assert (await analyst_client.get("/api/machines/custom.nope")).status_code == 404
    assert (await analyst_client.get("/api/machines/" + "x" * 300)).status_code == 404


async def test_create_assigns_custom_ref_and_audits(
    analyst_client: Client, audit_log: AuditReader
) -> None:
    body = await create(analyst_client)
    assert body["ref"].startswith("custom.") and body["source"] == "custom"
    assert body["version"] == 1 and body["editable"] is True
    assert body["created_by"]["username"] == "ana" and body["yaml"] == CUSTOM_YAML
    [entry] = await audit_log(action="machine.created")
    assert entry["target"] == body["ref"] and entry["details"]["name"] == "Mi machine"
    got = await analyst_client.get(f"/api/machines/{body['ref']}")
    assert got.status_code == 200 and got.json()["display_name"] == "Mi machine"


async def test_yaml_id_is_ignored_and_must_be_custom(analyst_client: Client) -> None:
    body = await create(analyst_client, "id: custom.mine\n" + CUSTOM_YAML)
    assert body["ref"] != "custom.mine"
    r = await analyst_client.post("/api/machines", json={"yaml": PACKAGE_YAML})
    assert r.status_code == 422
    assert r.json()["detail"] == "machine_invalid"
    assert "id_namespace" in {p["code"] for p in r.json()["problems"]}


async def test_invalid_yaml_gives_problems_with_position(analyst_client: Client) -> None:
    r = await analyst_client.post("/api/machines", json={"yaml": custom_yaml(run="demo.x.unknown")})
    assert r.status_code == 422
    [problem] = r.json()["problems"]
    assert problem["code"] == "unknown_transform" and problem["line"] == 5


async def test_yaml_over_64_kib_is_rejected(analyst_client: Client) -> None:
    big = CUSTOM_YAML + "#" + "x" * (64 * 1024) + "\n"
    r = await analyst_client.post("/api/machines", json={"yaml": big})
    assert r.status_code == 422
    assert [p["code"] for p in r.json()["problems"]] == ["too_large"]


@pytest.mark.parametrize("role", ["viewer", "auditor"])
async def test_readers_read_but_do_not_write(
    role: str, analyst_client: Client, make_user: MakeClient
) -> None:
    mine = await create(analyst_client)
    reader = await make_user(f"lector_{role}", role)
    assert (await reader.get("/api/machines")).status_code == 200
    assert (await reader.get(f"/api/machines/{mine['ref']}")).status_code == 200
    v = await reader.post("/api/machines/validate", json={"yaml": CUSTOM_YAML})
    assert v.status_code == 200
    calls = [
        reader.post("/api/machines", json={"yaml": CUSTOM_YAML}),
        reader.put(f"/api/machines/{mine['ref']}", json={"yaml": CUSTOM_YAML, "version": 1}),
        reader.delete(f"/api/machines/{mine['ref']}"),
        reader.post(f"/api/machines/{mine['ref']}/duplicate"),
        reader.put("/api/machines/demo.footprint", json={"yaml": CUSTOM_YAML, "version": 1}),
    ]
    for call in calls:
        r = await call
        assert (r.status_code, r.json()["detail"]) == (403, "forbidden")
    await reader.aclose()


async def test_editing_someone_elses_machine_is_forbidden_but_admin_can(
    analyst_client: Client, make_user: MakeClient, admin: Client
) -> None:
    mine = await create(analyst_client)
    other = await make_user("berta")
    listed = {m["ref"]: m for m in (await other.get("/api/machines")).json()}
    assert listed[mine["ref"]]["editable"] is False  # la ven todos, la edita su autor
    put = {"yaml": custom_yaml("Cambio"), "version": 1}
    assert (await other.put(f"/api/machines/{mine['ref']}", json=put)).status_code == 403
    assert (await other.delete(f"/api/machines/{mine['ref']}")).status_code == 403
    r = await admin.put(f"/api/machines/{mine['ref']}", json=put)
    assert r.status_code == 200 and r.json()["version"] == 2
    assert (await admin.delete(f"/api/machines/{mine['ref']}")).status_code == 204
    await other.aclose()


async def test_package_machines_are_read_only(analyst_client: Client, admin: Client) -> None:
    put = {"yaml": CUSTOM_YAML, "version": 1}
    for client in (analyst_client, admin):
        r = await client.put("/api/machines/demo.footprint", json=put)
        assert (r.status_code, r.json()["detail"]) == (409, "machine_readonly")
        r = await client.delete("/api/machines/demo.footprint")
        assert (r.status_code, r.json()["detail"]) == (409, "machine_readonly")
    assert (await analyst_client.delete("/api/machines/demo.nope")).status_code == 404


async def test_update_with_version(analyst_client: Client, audit_log: AuditReader) -> None:
    mine = await create(analyst_client)
    url = f"/api/machines/{mine['ref']}"
    r = await analyst_client.put(url, json={"yaml": custom_yaml("Otra"), "version": 1})
    assert r.status_code == 200
    assert r.json()["version"] == 2 and r.json()["display_name"] == "Otra"
    stale = await analyst_client.put(url, json={"yaml": custom_yaml("Vieja"), "version": 1})
    assert stale.status_code == 409
    assert stale.json()["detail"] == "version_conflict" and stale.json()["version"] == 2
    bad = await analyst_client.put(url, json={"yaml": "steps: []", "version": 2})
    assert bad.status_code == 422
    assert (await analyst_client.get(url)).json()["display_name"] == "Otra"
    [entry] = await audit_log(action="machine.updated")
    assert entry["details"]["version"] == 2


async def test_concurrent_updates_with_same_version_only_one_wins(analyst_client: Client) -> None:
    mine = await create(analyst_client)
    url = f"/api/machines/{mine['ref']}"
    results = await asyncio.gather(
        *(
            analyst_client.put(url, json={"yaml": custom_yaml(f"N{i}"), "version": 1})
            for i in range(4)
        )
    )
    codes = sorted(r.status_code for r in results)
    assert codes == [200, 409, 409, 409]
    assert (await analyst_client.get(url)).json()["version"] == 2


async def test_delete_removes_its_triggers_and_stops_its_schedules(
    analyst_client: Client, audit_log: AuditReader
) -> None:
    mine = await create(analyst_client)
    ref = mine["ref"]
    _, graph_id = await new_graph(analyst_client)
    async with get_engine().begin() as conn:
        user_id = await conn.scalar(text("SELECT id FROM users WHERE username = 'ana'"))
        await conn.execute(
            text("INSERT INTO graph_triggers (graph_id, machine_ref) VALUES (:g, :r)"),
            {"g": graph_id, "r": ref},
        )
        await conn.execute(
            text(
                "INSERT INTO machine_schedules (id, graph_id, machine_ref, cron, tz,"
                " input_entity_ids, created_by) VALUES (gen_random_uuid(), :g, :r, '0 7 * * *',"
                " 'UTC', '{}', :u)"
            ),
            {"g": graph_id, "r": ref, "u": user_id},
        )
    assert (await analyst_client.delete(f"/api/machines/{ref}")).status_code == 204
    assert (await analyst_client.get(f"/api/machines/{ref}")).status_code == 404
    async with get_engine().connect() as conn:
        left = await conn.scalar(
            text("SELECT count(*) FROM graph_triggers WHERE machine_ref = :r"), {"r": ref}
        )
        sched = (
            await conn.execute(
                text(
                    "SELECT enabled, stopped_reason FROM machine_schedules WHERE machine_ref = :r"
                ),
                {"r": ref},
            )
        ).one()
    assert left == 0
    # la programación no desaparece: queda detenida con aviso (F5-18, docs/api/F5.md §5)
    assert sched.enabled is False and sched.stopped_reason == "machine_missing"
    [entry] = await audit_log(action="machine.deleted")
    assert entry["details"]["triggers"] == 1 and entry["details"]["schedules"] == 1


async def test_duplicate_package_machine(analyst_client: Client, audit_log: AuditReader) -> None:
    r = await analyst_client.post("/api/machines/demo.footprint/duplicate")
    assert r.status_code == 201, r.text
    copy = r.json()
    assert copy["source"] == "custom" and copy["editable"] is True
    assert "id: demo.footprint" not in copy["yaml"]
    assert "display_name: Huella demo" in copy["yaml"]  # el resto del texto se conserva
    again = await analyst_client.post(f"/api/machines/{copy['ref']}/duplicate")
    assert again.status_code == 201 and again.json()["ref"] != copy["ref"]
    [first, second] = await audit_log(action="machine.duplicated")
    assert {first["details"]["from"], second["details"]["from"]} == {
        "demo.footprint",
        copy["ref"],
    }
    assert (await analyst_client.post("/api/machines/demo.nope/duplicate")).status_code == 404


async def test_quota_of_200_custom_machines(
    analyst_client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(definitions, "MAX_CUSTOM_PER_USER", 2)
    await create(analyst_client)
    await create(analyst_client)
    for call in (
        analyst_client.post("/api/machines", json={"yaml": CUSTOM_YAML}),
        analyst_client.post("/api/machines/demo.footprint/duplicate"),
    ):
        r = await call
        assert (r.status_code, r.json()["detail"]) == (409, "quota_exceeded")


async def test_quota_holds_under_concurrency(
    analyst_client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(definitions, "MAX_CUSTOM_PER_USER", 3)
    results = await asyncio.gather(
        *(analyst_client.post("/api/machines", json={"yaml": CUSTOM_YAML}) for _ in range(6))
    )
    assert sorted(r.status_code for r in results) == [201, 201, 201, 409, 409, 409]


async def test_default_quota_is_200(demo_machines: MachineRegistry) -> None:
    assert definitions.MAX_CUSTOM_PER_USER == 200
