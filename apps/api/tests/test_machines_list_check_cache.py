"""Listar machines no repite la validación semántica de las que no cambiaron (hallazgo de
seguridad F11 del 21/12/2026), y el resultado sigue siendo correcto cuando cambian la machine,
los transforms o el catálogo."""

from typing import Any

import pytest

from rastro_api.core.machines import validation
from tests.machine_fixtures import CUSTOM_YAML, analyst_client, demo_machines
from tests.test_machines_validate import disable

pytestmark = pytest.mark.usefixtures("demo_machines")
__all__ = ["analyst_client", "demo_machines"]

# Con expresiones y regex: lo caro de validar.
HEAVY_YAML = """\
display_name: Pesada
input: rastro.DNSName
steps:
  - run: demo.x.dns_to_ip
  - filter: {where: "value matches '^1[0-9]+' and entity.ip_scope == 'public'"}
"""


def count_validations(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []
    real = validation.validate_machine

    def counting(*a: Any, **k: Any) -> Any:
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(validation, "validate_machine", counting)
    return calls


async def listed(client: Any) -> dict[str, Any]:
    r = await client.get("/api/machines")
    assert r.status_code == 200, r.text
    return {m["ref"]: m for m in r.json()}


async def test_listing_again_does_not_revalidate(
    analyst_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    for yaml in (CUSTOM_YAML, HEAVY_YAML):
        assert (await analyst_client.post("/api/machines", json={"yaml": yaml})).status_code == 201
    first = await listed(analyst_client)
    calls = count_validations(monkeypatch)
    for _ in range(3):
        assert await listed(analyst_client) == first
    assert calls == []


async def test_disabling_a_transform_refreshes_the_cached_check(
    analyst_client: Any, admin: Any
) -> None:
    mine = (await analyst_client.post("/api/machines", json={"yaml": HEAVY_YAML})).json()
    before = await listed(analyst_client)
    assert before[mine["ref"]]["available"] is True
    await disable(admin, "demo.x.dns_to_ip")
    after = await listed(analyst_client)
    assert after[mine["ref"]]["available"] is False
    assert after[mine["ref"]]["unavailable"] == [
        {"transform": "demo.x.dns_to_ip", "code": "disabled_transform"}
    ]
    assert after["demo.footprint"]["available"] is False


async def test_editing_the_machine_refreshes_the_cached_check(
    analyst_client: Any, admin: Any
) -> None:
    await disable(admin, "demo.x.slow")
    mine = (await analyst_client.post("/api/machines", json={"yaml": CUSTOM_YAML})).json()
    assert (await listed(analyst_client))[mine["ref"]]["available"] is True
    slow = "display_name: Lenta\ninput: rastro.Domain\nsteps:\n  - run: demo.x.slow\n"
    r = await analyst_client.put(
        f"/api/machines/{mine['ref']}", json={"yaml": slow, "version": mine["version"]}
    )
    assert r.status_code == 200, r.text
    after = (await listed(analyst_client))[mine["ref"]]
    assert after["available"] is False
    assert after["unavailable"] == [{"transform": "demo.x.slow", "code": "disabled_transform"}]
