"""«Huella de dominio» (core.domain_footprint) con el stub de fuentes (F5 · E9b)."""

from typing import Any

from tests.conftest import Client
from tests.graph_api_helpers import state
from tests.machine_examples_fixtures import (
    answer,
    by_type,
    ctx,
    fresh_cache,
    graph_with,
    run_machine,
    stub_url,
)
from tests.machine_run_fixtures import drain, get_run

__all__ = ["ctx", "fresh_cache", "stub_url"]
pytest_plugins = ["tests.machine_run_fixtures"]
REF = "core.domain_footprint"
DOMAIN = "empresa.example"


CRT_NAMES = {
    f"{n}.{DOMAIN}"
    for n in ("www", "mail", "vpn", "dev", "test", "staging", "api", "old", "admin-legacy")
}
INTERNETDB_NAMES = {"www.example", "app.example"}


async def test_continue_adds_rdap(admin: Client, ctx: dict[str, Any]) -> None:
    gid, ids = await graph_with(admin, "rastro.Domain", DOMAIN)
    run = await run_machine(admin, ctx, REF, gid, ids)
    assert run["status"] == "waiting_user", run
    assert run["prompt"]["implicit"] is False and "RDAP" in run["prompt"]["text"]
    kinds = [s["kind"] for s in run["steps"]]
    assert kinds[:3] == ["run", "select", "parallel"] and kinds[-1] == "prompt_user"
    st = await state(admin, gid)
    assert set(by_type(st, "rastro.DNSName")) == CRT_NAMES | INTERNETDB_NAMES
    assert set(by_type(st, "rastro.IPv4Address")) == {"203.0.113.10"}
    assert set(by_type(st, "rastro.MXRecord")) == {"mx1.example.net"}
    assert set(by_type(st, "rastro.NSRecord")) == {"ns1.example.net"}
    assert set(by_type(st, "rastro.Port")) == {"22", "80", "443", "3389"}
    assert set(by_type(st, "rastro.CVE")) == {"CVE-2099-0001", "CVE-2099-0002"}
    assert not {"rastro.EmailAddress", "rastro.Organization"} & {
        e["type_id"] for e in st["entities"]
    }
    assert (await answer(admin, run, "continue")).status_code == 202
    await drain(ctx, rounds=60)
    # RDAP trae datos personales: además de la pregunta de la machine, la confirmación implícita
    implicit = await get_run(admin, run["id"])
    assert implicit["status"] == "waiting_user" and implicit["prompt"]["implicit"] is True
    assert implicit["prompt"]["reasons"] == ["personal_data"]
    assert (await answer(admin, implicit, "continue")).status_code == 202
    await drain(ctx, rounds=60)
    done = await get_run(admin, run["id"])
    assert done["status"] == "done", done
    assert [s["kind"] for s in done["steps"]][-2:] == ["select", "run"]
    assert done["steps"][-1]["transform_run_ids"] and done["steps"][-1]["inputs"] == 1
    after = await state(admin, gid)
    assert set(by_type(after, "rastro.EmailAddress")) == {"contacto@empresa.example"}
    assert set(by_type(after, "rastro.Organization")) == {
        "Empresa Ejemplo SA",
        "Registrador Ejemplo SL",
    }
    assert {"ns1.example.net", "ns2.example.net"} == set(by_type(after, "rastro.NSRecord"))
    assert len(after["entities"]) > len(st["entities"])
    # lo anterior no cambia por responder «continuar»
    assert set(by_type(after, "rastro.Port")) == {"22", "80", "443", "3389"}
    assert set(by_type(after, "rastro.Domain")) == {DOMAIN}


async def test_confirm_at_launch_skips_the_implicit_prompt(
    admin: Client, ctx: dict[str, Any]
) -> None:
    gid, ids = await graph_with(admin, "rastro.Domain", DOMAIN)
    run = await run_machine(admin, ctx, REF, gid, ids, confirm=True)
    assert run["status"] == "waiting_user" and run["prompt"]["implicit"] is False
    assert (await answer(admin, run, "continue")).status_code == 202
    await drain(ctx, rounds=60)
    assert (await get_run(admin, run["id"]))["status"] == "done"


async def _cancel_and_compare(
    admin: Client, ctx: dict[str, Any], gid: str, run: dict[str, Any], before: dict[str, Any]
) -> dict[str, Any]:
    r = await admin.post(f"/api/machine-runs/{run['id']}/cancel")
    assert r.status_code == 202 and r.json()["status"] == "cancelled"
    assert await drain(ctx) == 0
    got = await get_run(admin, run["id"])
    assert got["status"] == "cancelled"
    after = await state(admin, gid)
    assert sorted(e["id"] for e in after["entities"]) == sorted(e["id"] for e in before["entities"])
    assert not {"rastro.Person", "rastro.EmailAddress", "rastro.PhoneNumber"} & {
        e["type_id"] for e in after["entities"]
    }
    return got


async def test_cancel_at_the_prompt_leaves_no_rdap(admin: Client, ctx: dict[str, Any]) -> None:
    gid, ids = await graph_with(admin, "rastro.Domain", DOMAIN)
    run = await run_machine(admin, ctx, REF, gid, ids)
    assert run["status"] == "waiting_user"
    got = await _cancel_and_compare(admin, ctx, gid, run, await state(admin, gid))
    assert got["steps"][-1]["kind"] == "prompt_user" and got["jobs"] == run["jobs"]


async def test_stop_at_the_prompt_leaves_no_rdap(admin: Client, ctx: dict[str, Any]) -> None:
    gid, ids = await graph_with(admin, "rastro.Domain", DOMAIN)
    run = await run_machine(admin, ctx, REF, gid, ids)
    before = await state(admin, gid)
    r = await answer(admin, run, "stop")
    assert r.status_code == 202 and r.json()["status"] == "cancelled"
    after = await state(admin, gid)
    assert len(after["entities"]) == len(before["entities"])


async def test_cancel_at_the_implicit_prompt_leaves_no_rdap(
    admin: Client, ctx: dict[str, Any]
) -> None:
    gid, ids = await graph_with(admin, "rastro.Domain", DOMAIN)
    run = await run_machine(admin, ctx, REF, gid, ids)
    before = await state(admin, gid)
    assert (await answer(admin, run, "continue")).status_code == 202
    await drain(ctx, rounds=60)
    implicit = await get_run(admin, run["id"])
    assert implicit["prompt"]["implicit"] is True
    got = await _cancel_and_compare(admin, ctx, gid, implicit, before)
    assert got["jobs"] == run["jobs"]
