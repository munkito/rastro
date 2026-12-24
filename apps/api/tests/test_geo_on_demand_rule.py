"""Regla `source_on_demand_only` del validador de machines (F6b-1 D1): Nominatim solo a mano.

Se prueba la función pura `on_demand_problems`, sin base de datos: la regla va dentro de `check()`.
Vive en las pruebas de la API (AGPL) y no en las del paquete `geo` (Apache-2.0) porque importa el
núcleo (F8, ADR 0019).
"""

from pathlib import Path

import pytest

from rastro_api.core.machines.validation import Transforms, on_demand_problems
from rastro_sdk.loader import load_manifest
from rastro_sdk.machines.load import load_machine
from rastro_sdk.machines.model import MachineDef, TransformInfo
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[3] / "plugins" / "geo"
TO_LOC = "geo.nominatim.address_to_location"
TO_ADDR = "geo.nominatim.location_to_address"
SPECS = {s.id: s for s in load_transforms(load_manifest(PKG))}
TRANSFORMS = Transforms(
    {tid: TransformInfo.from_spec(s) for tid, s in SPECS.items()},
    {**SPECS},
)


def machine(*, schedule: str = "", trigger: str = "", step: str = TO_LOC) -> MachineDef:
    text = f"display_name: Prueba\ninput: rastro.Address\nsteps:\n  - run: {step}\n"
    if trigger:
        text += f"triggers:\n  - when: \"entity.type == 'rastro.Address'\"\n    run: {trigger}\n"
    if schedule:
        text += f'schedule: "{schedule}"\n'
    return load_machine(text, source="custom")


def test_manual_machine_with_nominatim_is_fine() -> None:
    assert on_demand_problems(machine(), TRANSFORMS) == []


@pytest.mark.parametrize("tid", [TO_LOC, TO_ADDR])
def test_scheduled_machine_is_rejected(tid: str) -> None:
    problems = on_demand_problems(machine(schedule="0 7 * * 1", step=tid), TRANSFORMS)
    assert [(p.code, p.path) for p in problems] == [("source_on_demand_only", "steps/0/run")]
    assert "geo.nominatim" in problems[0].message and "programación" in problems[0].message
    assert problems[0].line > 0


@pytest.mark.parametrize("tid", [TO_LOC, TO_ADDR])
def test_trigger_is_rejected_even_if_steps_are_manual(tid: str) -> None:
    problems = on_demand_problems(machine(trigger=tid), TRANSFORMS)
    assert [(p.code, p.path) for p in problems] == [("source_on_demand_only", "triggers/0/run")]
    assert "trigger" in problems[0].message


def test_other_sources_are_not_affected() -> None:
    info = TRANSFORMS.infos[TO_LOC]
    no_source = Transforms({TO_LOC: info}, {})  # sin especificación: la regla no tiene fuente
    assert on_demand_problems(machine(schedule="0 7 * * 1"), no_source) == []


def test_problem_is_blocking() -> None:
    from rastro_sdk.machines.model import blocking

    problems = on_demand_problems(machine(schedule="0 7 * * 1"), TRANSFORMS)
    assert blocking(problems) == problems
