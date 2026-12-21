"""Machines: sin trabajo de CPU en el bucle de eventos ni repetido al listar (S5A: F1, F4, F8)."""

import threading
from typing import Any

import pytest

from rastro_api.core.machines import registry as reg_mod
from rastro_api.routers import machines as router_mod
from tests.machine_fixtures import CUSTOM_YAML, analyst_client, demo_machines

pytestmark = pytest.mark.usefixtures("demo_machines")
__all__ = ["analyst_client", "demo_machines"]


def _spy(monkeypatch: pytest.MonkeyPatch, module: Any, name: str) -> list[int]:
    """Anota el hilo desde el que se llama a `module.name`."""
    real = getattr(module, name)
    threads: list[int] = []

    def wrapper(*a: Any, **k: Any) -> Any:
        threads.append(threading.get_ident())
        return real(*a, **k)

    monkeypatch.setattr(module, name, wrapper)
    return threads


async def test_validate_and_create_load_off_the_event_loop(
    analyst_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    main = threading.get_ident()
    seen = _spy(monkeypatch, router_mod, "load_machine")
    from rastro_api.core.machines import definitions

    seen_create = _spy(monkeypatch, definitions, "load_machine")
    r = await analyst_client.post("/api/machines/validate", json={"yaml": CUSTOM_YAML})
    assert r.status_code == 200 and r.json()["valid"] is True
    r = await analyst_client.post("/api/machines", json={"yaml": CUSTOM_YAML})
    assert r.status_code == 201
    assert seen and seen_create
    assert main not in seen and main not in seen_create


async def test_list_does_not_reparse_unchanged_custom_machines(
    analyst_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = await analyst_client.post("/api/machines", json={"yaml": CUSTOM_YAML})
    assert r.status_code == 201
    first = (await analyst_client.get("/api/machines")).json()
    calls: list[int] = []
    real = reg_mod.load_machine

    def counting(*a: Any, **k: Any) -> Any:
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(reg_mod, "load_machine", counting)
    for _ in range(3):
        again = (await analyst_client.get("/api/machines")).json()
        assert again == first
    assert calls == []


async def test_update_invalidates_the_cached_load(analyst_client: Any) -> None:
    mine = (await analyst_client.post("/api/machines", json={"yaml": CUSTOM_YAML})).json()
    await analyst_client.get("/api/machines")
    changed = CUSTOM_YAML.replace("Mi machine", "Otro nombre")
    r = await analyst_client.put(
        f"/api/machines/{mine['ref']}", json={"yaml": changed, "version": mine["version"]}
    )
    assert r.status_code == 200
    names = [m["display_name"] for m in (await analyst_client.get("/api/machines")).json()]
    assert "Otro nombre" in names and "Mi machine" not in names


async def test_oversized_steps_list_is_a_422_problem(analyst_client: Any) -> None:
    text = "display_name: X\ninput: rastro.DNSName\nsteps:\n" + "  - 0\n" * 5000
    r = await analyst_client.post("/api/machines/validate", json={"yaml": text})
    assert r.status_code == 200
    body = r.json()
    assert body["valid"] is False
    assert [(p["path"], p["code"]) for p in body["problems"]] == [("steps", "too_many_steps")]
