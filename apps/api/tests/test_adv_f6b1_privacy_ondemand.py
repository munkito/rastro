"""F6b1-25 y F2-10: Nominatim solo bajo demanda (`source_on_demand_only` en programaciones y
triggers), y los triggers de transforms `personal_data` piden confirmación."""

# ruff: noqa: E501

from typing import Any

import pytest

from tests.conftest import Client
from tests.f6b1_privacy_support import INPUTS
from tests.graph_api_helpers import add, new_graph, post_ok

HEAD = "display_name: Adv\ninput: rastro.Address\n"
STEP = "steps:\n  - run: geo.nominatim.address_to_location\n"
SCHEDULE = "schedule: '0 7 * * 1'\n"
TRIGGER = (
    "triggers:\n  - when: \"entity.type == 'rastro.Address'\"\n"
    "    run: geo.nominatim.address_to_location\n"
)
OTHER_STEP = "steps:\n  - run: core.dns.domain_to_ipv4\n"


async def validate(client: Client, yaml: str) -> set[str]:
    r = await client.post("/api/machines/validate", json={"yaml": yaml})
    assert r.status_code == 200, r.text[:300]
    return {p["code"] for p in r.json()["problems"]}


async def test_manual_machine_with_nominatim_is_valid(admin: Client) -> None:
    """F6b1-25: usar Nominatim en una machine manual sigue siendo válido."""
    assert "source_on_demand_only" not in await validate(admin, HEAD + STEP)


@pytest.mark.parametrize(
    "extra",
    [SCHEDULE, TRIGGER],
    ids=["schedule", "trigger"],
)
async def test_scheduled_or_triggered_nominatim_does_not_validate(
    admin: Client, extra: str
) -> None:
    """F6b1-25: con una programación o un trigger, la machine con Nominatim da `source_on_demand_only`."""
    yaml = HEAD + (STEP if extra == SCHEDULE else OTHER_STEP) + extra
    assert "source_on_demand_only" in await validate(admin, yaml)


async def test_schedule_plus_step_in_trigger_also_refused(admin: Client) -> None:
    """Nominatim en el paso de una machine programada Y en un trigger: sigue rechazada."""
    codes = await validate(admin, HEAD + STEP + SCHEDULE + TRIGGER)
    assert "source_on_demand_only" in codes


async def test_refused_machine_cannot_be_saved(admin: Client) -> None:
    """F6b1-25: «no se valida»: tampoco se puede guardar una machine así."""
    r = await admin.post("/api/machines", json={"yaml": HEAD + STEP + SCHEDULE})
    assert r.status_code in (400, 409, 422), r.text[:300]
    assert "source_on_demand_only" in r.text


async def test_parallel_and_nested_steps_do_not_hide_nominatim(admin: Client) -> None:
    """Esconder Nominatim dentro de `parallel` no esquiva la regla."""
    steps = (
        "steps:\n  - parallel:\n      - run: geo.nominatim.address_to_location\n"
        "      - run: core.dns.domain_to_ipv4\n"
    )
    codes = await validate(admin, HEAD + steps + SCHEDULE)
    assert "source_on_demand_only" in codes


async def test_other_sources_are_still_allowed_in_schedules(admin: Client) -> None:
    """La regla es solo de Nominatim: una machine programada de otra fuente no la dispara."""
    head = "display_name: Adv\ninput: rastro.Domain\n"
    assert "source_on_demand_only" not in await validate(admin, head + OTHER_STEP + SCHEDULE)


async def test_shipped_machines_untouched(admin: Client) -> None:
    """Las machines de ejemplo (programadas) no usan Nominatim: siguen disponibles."""
    r = await admin.get("/api/machines")
    assert r.status_code == 200
    assert "core.exposed_surface" in r.text


PD_YAML = (
    "display_name: Sanciones\ninput: rastro.Person\n"
    "steps:\n  - run: sanctions.lists.person\n"
    "triggers:\n  - when: \"entity.type == 'rastro.Person'\"\n    run: sanctions.lists.person\n"
)


async def person_graph(admin: Client) -> tuple[str, str, str]:
    case_id, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add(INPUTS["sanctions.lists.person"][1], type_id="rastro.Person"))
    r = await admin.post("/api/machines", json={"yaml": PD_YAML})
    assert r.status_code == 201, r.text[:400]
    body: dict[str, Any] = r.json()
    return case_id, gid, str(body.get("ref") or f"custom.{body['id']}")


async def test_trigger_with_personal_data_needs_confirmation(admin: Client) -> None:
    """F2-10 de extremo a extremo: activar un trigger de `sanctions.lists.person` sin `confirm`
    da 428 con la razón `personal_data`."""
    _, gid, ref = await person_graph(admin)
    r = await admin.put(f"/api/graphs/{gid}/triggers/{ref}", json={"enabled": True})
    assert r.status_code == 428, r.text
    assert "personal_data" in r.json().get("reasons", [])


async def test_trigger_with_personal_data_refused_without_legal_basis(admin: Client) -> None:
    """F2-10: con el caso cerrado, ni confirmando se activa (403 `legal_basis_required`)."""
    case_id, gid, ref = await person_graph(admin)
    await admin.patch(f"/api/cases/{case_id}", json={"status": "closed"})
    r = await admin.put(
        f"/api/graphs/{gid}/triggers/{ref}",
        json={"enabled": True, "confirm": True, "disclaimers_accepted": True},
    )
    assert (r.status_code, r.json()["detail"]) == (403, "legal_basis_required"), r.text
