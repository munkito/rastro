"""«Análisis de hash» con el stub de VirusTotal y una clave de prueba cifrada (F5 · E9b)."""

from typing import Any

from sqlalchemy import text

from rastro_api.db.base import get_engine
from tests.conftest import Client
from tests.machine_examples_fixtures import (
    FAKE_KEY,
    answer,
    ctx,
    entities,
    fresh_cache,
    graph_with,
    run_machine,
    store_fake_key,
    stub_url,
)
from tests.machine_run_fixtures import drain, get_run

__all__ = ["ctx", "fresh_cache", "stub_url"]
pytest_plugins = ["tests.machine_run_fixtures"]
REF = "core.hash_analysis"
BAD, CLEAN = "a" * 64, "b" * 64


async def test_detected_hash_is_red_and_clean_one_is_filtered_out(
    admin: Client, ctx: dict[str, Any]
) -> None:
    await store_fake_key()
    gid, ids = await graph_with(admin, "rastro.SHA256Hash", BAD, CLEAN)
    run = await run_machine(admin, ctx, REF, gid, ids, confirm=True)
    assert run["status"] == "done", run
    assert [(s["kind"], s["inputs"], s["outputs"]) for s in run["steps"]] == [
        ("run", 2, 2), ("filter", 2, 1), ("bookmark", 1, 1),
    ]  # fmt: skip
    hashes = await entities(admin, gid, "rastro.SHA256Hash")
    assert hashes[BAD]["bookmark"] == "red" and hashes[CLEAN]["bookmark"] is None
    assert hashes[BAD]["properties"]["vt_malicious"] == 58
    assert hashes[CLEAN]["properties"]["vt_malicious"] == 0


async def test_the_key_triggers_the_implicit_confirmation(
    admin: Client, ctx: dict[str, Any]
) -> None:
    await store_fake_key()
    gid, ids = await graph_with(admin, "rastro.SHA256Hash", BAD)
    run = await run_machine(admin, ctx, REF, gid, ids)
    assert run["status"] == "waiting_user" and run["prompt"]["implicit"] is True
    assert run["jobs"] == 0 and run["prompt"]["reasons"]
    assert (await answer(admin, run, "continue")).status_code == 202
    await drain(ctx, rounds=60)
    done = await get_run(admin, run["id"])
    assert done["status"] == "done" and done["jobs"] == 1
    assert (await entities(admin, gid, "rastro.SHA256Hash"))[BAD]["bookmark"] == "red"


async def test_stored_key_is_encrypted_and_never_in_the_graph(
    admin: Client, ctx: dict[str, Any]
) -> None:
    await store_fake_key()
    async with get_engine().connect() as conn:
        raw = (
            await conn.execute(text("SELECT ciphertext FROM api_keys WHERE source_id='virustotal'"))
        ).scalar_one()
    assert FAKE_KEY not in raw
    gid, ids = await graph_with(admin, "rastro.SHA256Hash", BAD)
    run = await run_machine(admin, ctx, REF, gid, ids, confirm=True)
    assert FAKE_KEY not in str(run) and FAKE_KEY not in str(
        await entities(admin, gid, "rastro.SHA256Hash")
    )


async def test_without_a_key_the_run_fails_clearly(admin: Client, ctx: dict[str, Any]) -> None:
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM api_keys WHERE source_id = 'virustotal'"))
    gid, ids = await graph_with(admin, "rastro.SHA256Hash", BAD)
    r = await admin.post(
        f"/api/graphs/{gid}/machine-runs",
        json={"machine_ref": REF, "entity_ids": ids, "confirm": True, "disclaimers_accepted": True},
    )
    assert r.status_code == 202, r.text
    await drain(ctx, rounds=60)
    got = await get_run(admin, r.json()["id"])
    assert got["status"] == "error" and got["error"]["code"] == "api_key_missing"
    assert (await entities(admin, gid, "rastro.SHA256Hash"))[BAD]["bookmark"] is None
