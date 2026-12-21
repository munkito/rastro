"""`load_machine` no gasta tiempo cuadrático con listas enormes (S5A: F1, F8).

Se mide el trabajo (cuántas veces se llega a jsonschema y cuántos problemas salen), no el tiempo.
"""

from unittest import mock

import pytest

from rastro_sdk.machines import load as load_mod
from rastro_sdk.machines.load import load_machine
from rastro_sdk.machines.model import MAX_MACHINE_BYTES, MAX_STEPS, MachineError, Problem


def problems(text: str) -> list[Problem]:
    with pytest.raises(MachineError) as exc:
        load_machine(text, source="custom")
    return exc.value.problems


def doc(steps: str, inp: str = "domain.Domain") -> str:
    return f"display_name: X\ninput: {inp}\nsteps:\n{steps}"


def test_steps_enormes_se_rechazan_antes_de_jsonschema() -> None:
    n = MAX_MACHINE_BYTES // 4
    text = doc("".join("  - 0\n" for _ in range(n))[: MAX_MACHINE_BYTES - 100])
    with mock.patch.object(load_mod, "validator") as val:
        found = problems(text)
    val.assert_not_called()
    assert [(p.path, p.code) for p in found] == [("steps", "too_many_steps")]


def test_steps_hasta_el_doble_del_tope_pasan_a_jsonschema() -> None:
    text = doc("".join("  - 0\n" for _ in range(2 * MAX_STEPS)))
    found = problems(text)
    assert 0 < len(found) <= load_mod.MAX_PROBLEMS
    assert all(p.code == "invalid_step" for p in found)


def test_input_enorme_se_rechaza_antes_de_jsonschema() -> None:
    items = "".join(f"  - domain.T{i}\n" for i in range(2000))
    text = "display_name: X\ninput:\n" + items + "steps:\n  - wait: 1\n"
    with mock.patch.object(load_mod, "validator") as val:
        found = problems(text)
    val.assert_not_called()
    assert [(p.path, p.code) for p in found] == [("input", "too_long")]


def test_los_problemas_devueltos_tienen_tope() -> None:
    steps = "".join("  - {run: 1, run2: 2}\n" for _ in range(MAX_STEPS))
    found = problems(doc(steps))
    assert len(found) <= load_mod.MAX_PROBLEMS


def test_el_filtro_de_pasos_invalidos_es_lineal() -> None:
    probs = [Problem(f"steps/{i}", 1, 1, "invalid_step", "x") for i in range(50)]
    probs += [Problem(f"steps/{i}/run", 1, 1, "wrong_type", "x") for i in range(50)]
    out = load_mod._drop_under_invalid(probs)
    assert [p.code for p in out] == ["invalid_step"] * 50
