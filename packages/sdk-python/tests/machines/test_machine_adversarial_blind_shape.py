"""Adversariales a ciegas: forma, tipos y topes de la definición de machine (F5-03)."""

from __future__ import annotations

import contextlib

import pytest
from blind_helpers import BASE, codes, load, problems_of, steps_yaml

from rastro_sdk.machines.load import load_machine
from rastro_sdk.machines.model import MachineError

RUN = "run: core.dns.domain_to_ipv4"


def has(text: str, code: str, source: str = "core") -> None:
    cs = codes(text, source)
    assert code in cs, cs


@pytest.mark.parametrize(
    "tag", ["!!int abc", "!!float x", "!!null x", "!!str", "!!seq a", "!!map a"]
)
def test_bad_core_tags_never_escape(tag: str) -> None:
    t = BASE.replace("display_name: Prueba", f"display_name: {tag}")
    try:
        load_machine(t, source="core")
    except MachineError as e:
        assert e.problems
    # si carga, vale; lo que no vale es otra excepción


@pytest.mark.xfail(
    strict=True,
    reason="HALLAZGO: `display_name: !!bool maybe` lanza KeyError de PyYAML, no MachineError",
)
def test_bad_bool_tag_never_escapes() -> None:
    with contextlib.suppress(MachineError):
        load_machine(
            BASE.replace("display_name: Prueba", "display_name: !!bool maybe"), source="core"
        )


def test_limit_float_equal_to_int_is_normalised() -> None:
    m = load(steps_yaml(f"{RUN}\n    limit: 12.0"))
    assert m.steps[0].limit == 12 and isinstance(m.steps[0].limit, int)


def test_steps_as_dict_string_null_number() -> None:
    for v in ("{run: core.dns.domain_to_ipv4}", "hola", "null", "42", "true", "[]"):
        t = f"id: core.m1\ndisplay_name: P\ninput: rastro.Domain\nsteps: {v}\n"
        ps = problems_of(t)
        assert ps, v
        assert all(1 <= p.line <= t.count("\n") + 1 for p in ps)


def test_empty_steps_is_too_short() -> None:
    has("id: core.m1\ndisplay_name: P\ninput: rastro.Domain\nsteps: []\n", "too_short")


def test_null_step_and_scalar_steps() -> None:
    for s in ("null", "~", "42", "hola", "[run]", "{}"):
        ps = problems_of(steps_yaml(s))
        assert ps, s


def test_step_with_two_kinds_is_invalid_step() -> None:
    has(steps_yaml(f"{RUN}\n    wait: 5"), "invalid_step")
    has(steps_yaml("{filter: {type: rastro.Domain}, bookmark: red}"), "invalid_step")


def test_step_unknown_kind_is_invalid_step() -> None:
    has(steps_yaml("{exec: rm}"), "invalid_step")
    has(steps_yaml("{RUN: core.dns.domain_to_ipv4}"), "invalid_step")


def test_run_extra_key_unknown() -> None:
    has(steps_yaml(f"{RUN}\n    shell: x"), "unknown_key")


def test_nested_parallel_in_branch() -> None:
    t = steps_yaml(
        "parallel:\n      - run: core.dns.domain_to_ipv4\n        parallel: [{run: core.dns.domain_to_mx}]"  # noqa: E501
    )
    has(t, "nested_parallel")


def test_nested_parallel_as_branch() -> None:
    has(
        steps_yaml("parallel:\n      - parallel: [{run: core.dns.domain_to_mx}]"), "nested_parallel"
    )


def test_parallel_branch_counts() -> None:
    br = "".join("      - run: core.dns.domain_to_mx\n" for _ in range(8))
    assert "too_many_branches" not in codes(steps_yaml("parallel:\n" + br))
    has(
        steps_yaml("parallel:\n" + br + "      - run: core.dns.domain_to_mx\n"), "too_many_branches"
    )
    has(steps_yaml("parallel: []"), "too_short")
    assert problems_of(steps_yaml("parallel: {run: core.dns.domain_to_mx}"))


@pytest.mark.parametrize(
    "v", ["0", "-1", "13", "11", "true", "false", "'12'", "null", "[12]", ".nan", "1e3", "100000"]
)
def test_limit_invalid_values(v: str) -> None:
    ps = problems_of(steps_yaml(f"{RUN}\n    limit: {v}"))
    assert ps, v
    assert any(p.code in {"limit_invalid", "wrong_type"} for p in ps), (v, ps)


def test_limit_valid_values_ok() -> None:
    for v in (12, 50, 256, 1000, 10000):
        assert not problems_of(steps_yaml(f"{RUN}\n    limit: {v}"))


def test_limit_bool_is_not_int() -> None:
    # YAML `true` no es 1; y 1 no está en la lista. Nunca debe pasar.
    assert problems_of(steps_yaml(f"{RUN}\n    limit: true"))


@pytest.mark.parametrize(
    "v",
    ["0", "-5", "10001", "99999999999999999999", "'5'", "true", ".inf", ".nan", "null", "5000.5"],
)
def test_max_entities_bad(v: str) -> None:
    t = BASE.replace("input:", f"max_entities: {v}\ninput:")
    ps = problems_of(t)
    assert ps, v
    assert all(1 <= p.line <= t.count("\n") + 1 and p.col >= 1 for p in ps)


def test_max_entities_edges() -> None:
    for v in (1, 10000):
        assert not problems_of(BASE.replace("input:", f"max_entities: {v}\ninput:"))
    has(BASE.replace("input:", "max_entities: 10001\ninput:"), "max_entities_range")
    has(BASE.replace("input:", "max_entities: 0\ninput:"), "max_entities_range")


@pytest.mark.parametrize(
    "v", ["59", "86401", "0", "-1", "'3600'", "true", "null", "3600.5", "99999999999"]
)
def test_prompt_timeout_bad(v: str) -> None:
    ps = problems_of(steps_yaml(f"prompt_user: {{text: hola, timeout: {v}}}"))
    assert ps, v


def test_prompt_timeout_edges_ok_and_codes() -> None:
    for v in (60, 86400, 3600):
        assert not problems_of(steps_yaml(f"prompt_user: {{text: hola, timeout: {v}}}"))
    has(steps_yaml("prompt_user: {text: hola, timeout: 59}"), "prompt_timeout_range")
    has(steps_yaml("prompt_user: {text: hola, timeout: 86401}"), "prompt_timeout_range")


def test_prompt_text_caps() -> None:
    assert not problems_of(steps_yaml("prompt_user: " + "'" + "a" * 500 + "'"))
    has(steps_yaml("prompt_user: " + "'" + "a" * 501 + "'"), "too_long")
    has(steps_yaml("prompt_user: {text: '" + "a" * 501 + "'}"), "too_long")
    assert problems_of(steps_yaml("prompt_user: ''"))
    assert problems_of(steps_yaml("prompt_user: {text: ''}"))
    assert problems_of(steps_yaml("prompt_user: {timeout: 60}"))
    assert problems_of(steps_yaml("prompt_user: 42"))
    assert problems_of(steps_yaml("prompt_user: [a]"))


def test_display_name_and_description_caps() -> None:
    assert not problems_of(BASE.replace("Prueba", "a" * 128))
    has(BASE.replace("Prueba", "a" * 129), "too_long")
    assert problems_of(BASE.replace("display_name: Prueba", "display_name: ''"))
    has(BASE + "description: " + "'" + "d" * 2001 + "'\n", "too_long")
    assert not problems_of(BASE + "description: " + "'" + "d" * 2000 + "'\n")
    has(BASE + "display_name_en: " + "'" + "d" * 129 + "'\n", "too_long")


def test_length_counts_characters_not_bytes() -> None:
    assert not problems_of(BASE.replace("Prueba", "é" * 128))
    has(BASE.replace("Prueba", "é" * 129), "too_long")


def test_input_caps() -> None:
    ok = "[" + ", ".join(f"rastro.T{i}" for i in range(16)) + "]"
    assert "too_long" not in codes(BASE.replace("rastro.Domain", ok))
    bad = "[" + ", ".join(f"rastro.T{i}" for i in range(17)) + "]"
    has(BASE.replace("rastro.Domain", bad), "too_long")
    has(BASE.replace("rastro.Domain", "[]"), "too_short")
    assert problems_of(BASE.replace("rastro.Domain", "[rastro.Domain, rastro.Domain]"))
    assert problems_of(BASE.replace("rastro.Domain", "42"))
    assert problems_of(BASE.replace("rastro.Domain", "{a: b}"))
    assert problems_of(BASE.replace("rastro.Domain", "'RASTRO.domain'"))
    assert problems_of(BASE.replace("rastro.Domain", "'rastro.Do main'"))
    assert problems_of(BASE.replace("rastro.Domain", "'" + "r" * 101 + ".X'"))


def test_triggers_cap_8() -> None:
    tr = "  - {when: \"entity.type == 'rastro.Domain'\", run: core.dns.domain_to_mx}\n"
    assert "too_many_triggers" not in codes(BASE + "triggers:\n" + tr * 8)
    has(BASE + "triggers:\n" + tr * 9, "too_long")


def test_trigger_shapes() -> None:
    for tr in (
        "42",
        "{when: x}",
        "{run: core.dns.domain_to_mx}",
        "{when: '', run: core.dns.domain_to_mx}",
        "[a]",
        "null",
    ):
        assert problems_of(BASE + f"triggers: [{tr}]\n"), tr
    assert problems_of(BASE + "triggers: {when: x, run: y}\n")
    assert problems_of(BASE + "triggers: hola\n")


@pytest.mark.parametrize(
    "c", ["RED", "pink", "#ff0000", "1", "null", "[red]", "Red", " red", "red "]
)
def test_bookmark_colors_bad(c: str) -> None:
    ps = problems_of(
        steps_yaml(f"bookmark: '{c}'" if c not in {"null", "[red]", "1"} else f"bookmark: {c}")
    )
    assert ps, c


def test_bookmark_color_code() -> None:
    has(steps_yaml("bookmark: pink"), "bookmark_color")
    has(steps_yaml("select: {bookmark: pink}"), "bookmark_color")
    for c in ("red", "orange", "yellow", "green", "blue", "purple"):
        assert not problems_of(steps_yaml(f"bookmark: {c}"))


def test_yaml_bool_like_color_names() -> None:
    # `no`/`yes`/`on` son booleanos en YAML 1.1: nunca un color válido
    for c in ("yes", "no", "on", "off"):
        assert problems_of(steps_yaml(f"bookmark: {c}")), c


def test_wait_edges() -> None:
    assert not problems_of(steps_yaml("wait: 1"))
    assert not problems_of(steps_yaml("wait: 300"))
    has(steps_yaml("wait: 301"), "wait_too_long")
    for v in (
        "0",
        "-1",
        "1.5",
        "'5'",
        "true",
        "null",
        ".inf",
        ".nan",
        "[5]",
        "999999999999999999999",
    ):
        assert problems_of(steps_yaml(f"wait: {v}")), v


def test_delete_unselected_only_true() -> None:
    assert not problems_of(steps_yaml("delete_unselected: true"))
    for v in ("false", "1", "'true'", "null", "yes_", "[]"):
        assert problems_of(steps_yaml(f"delete_unselected: {v}")), v


def test_filter_select_empty_and_bad() -> None:
    for s in (
        "filter: {}",
        "select: {}",
        "filter: null",
        "filter: hola",
        "select: [a]",
        "filter: {where: ''}",
    ):
        assert problems_of(steps_yaml(s)), s
    assert problems_of(steps_yaml("filter: {foo: 1}"))
    assert problems_of(steps_yaml("filter: {where: " + "'" + "a" * 1001 + "'}"))


def test_settings_shapes() -> None:
    assert problems_of(steps_yaml(f"{RUN}\n    settings: [a]"))
    assert problems_of(steps_yaml(f"{RUN}\n    settings: {{a: [1]}}"))
    assert problems_of(steps_yaml(f"{RUN}\n    settings: {{a: {{b: 1}}}}"))
    assert problems_of(steps_yaml(f"{RUN}\n    settings: {{a: null}}"))
    big = "{" + ", ".join(f"s{i}: 1" for i in range(33)) + "}"
    assert problems_of(steps_yaml(f"{RUN}\n    settings: {big}"))
    assert problems_of(steps_yaml(f"{RUN}\n    settings: {{a: '" + "x" * 2049 + "'}}"))
    assert problems_of(steps_yaml(f"{RUN}\n    settings: {{'" + "k" * 65 + "': 1}}"))


def test_run_transform_id_shapes() -> None:
    for v in (
        "core.dns",
        "Core.dns.x",
        "core..x",
        "core.dns.x.y",
        "'../etc/passwd'",
        "''",
        "42",
        "[a]",
        "'core.dns.x\\n'",
    ):
        assert problems_of(steps_yaml(f"run: {v}")), v


def test_name_caps() -> None:
    assert not problems_of(steps_yaml(f"{RUN}\n    name: " + "n" * 100))
    assert problems_of(steps_yaml(f"{RUN}\n    name: " + "n" * 101))
    assert problems_of(steps_yaml(f"{RUN}\n    name: ''"))


def test_schedule_types() -> None:
    assert not problems_of(BASE + "schedule: null\n")
    for v in ("42", "[a]", "{a: b}", "true"):
        assert problems_of(BASE + f"schedule: {v}\n"), v
    assert problems_of(BASE + "schedule: '" + "x" * 101 + "'\n")


def test_unknown_top_level_and_case_variants() -> None:
    for k in ("Steps", "STEPS", "step", "inputs", "Input", "version", "__proto__", "constructor"):
        has(BASE + f"{k}: 1\n", "unknown_key")


@pytest.mark.xfail(
    strict=True,
    reason="HALLAZGO: un documento sin claves obligatorias da cada `missing_key` tres veces "
    "(problemas idénticos duplicados)",
)
def test_missing_keys_each_reported_once() -> None:
    ps = problems_of("id: core.m1\n")
    keyed = [p.message for p in ps if p.code == "missing_key"]
    assert len(keyed) == len(set(keyed)), keyed


@pytest.mark.xfail(
    strict=True,
    reason="HALLAZGO: la lista de problemas repite `missing_key` (3 veces cada uno)",
)
def test_problems_have_no_exact_duplicates_and_sorted() -> None:
    t = "id: core.m1\nzz: 1\naa: 2\ndisplay_name: ''\n"
    ps = problems_of(t)
    keys = [(p.line, p.col) for p in ps]
    assert keys == sorted(keys)
    assert len(set(ps)) == len(ps), "problemas duplicados"


def test_many_steps_shape_fast_and_no_crash() -> None:
    t = steps_yaml(*([RUN] * 49))
    assert not problems_of(t)


def test_load_returns_frozen_def() -> None:
    m = load(BASE)
    with pytest.raises(Exception):  # noqa: B017
        m.id = "x"  # type: ignore[misc]


def test_source_namespace_spoof() -> None:
    cases = [
        ("core.m1", "evil"),
        ("evil.m1", "core"),
        ("coree.m1", "core"),
        ("core2.m1", "core"),
        ("Core.m1", "core"),
        ("CORE.m1", "core"),
        ("core.", "core"),
        ("core", "core"),
        (".m1", "core"),
        ("core..m1", "core"),
        ("core.M1", "core"),
        ("c\u043ere.m1", "core"),  # o cirílica (U+043E)
        ("\uff43ore.m1", "core"),  # c de ancho completo
        ("core\u200b.m1", "core"),
        ("custom.m1", "core"),
        ("core.m1", "custom"),
    ]
    for mid, src in cases:
        t = BASE.replace("core.m1", mid)
        ps = problems_of(t, src)
        assert ps, (mid, src)
        assert any(p.code in {"id_namespace", "invalid_value"} for p in ps), (mid, src, ps)


def test_id_namespace_code_for_foreign_prefix() -> None:
    has(BASE.replace("core.m1", "evil.m1"), "id_namespace", source="core")
    has(BASE, "id_namespace", source="evil")


def test_custom_source_may_omit_id_but_not_spoof() -> None:
    no_id = BASE.replace("id: core.m1\n", "")
    assert load(no_id, source="custom").display_name == "Prueba"
    assert problems_of(no_id, "core"), "una machine de paquete sin id debe fallar"
    assert problems_of(no_id, "evil")
    has(BASE.replace("core.m1", "core.m1"), "id_namespace", source="custom")


def test_empty_or_odd_source() -> None:
    for src in ("", "core.", "a b", "Core"):
        try:
            ps = problems_of(BASE, src)
        except (ValueError, MachineError):
            continue
        assert ps, repr(src)


NL = '"{}\\n"'


@pytest.mark.xfail(
    strict=True,
    reason="HALLAZGO: los patrones del schema usan `$`, que casa antes de un salto final: "
    '`id: "core.m1\\n"` carga con el salto dentro del id (inyección en cabeceras, logs y claves)',
)
def test_id_with_trailing_newline_rejected() -> None:
    t = BASE.replace("id: core.m1", "id: " + NL.format("core.m1"))
    assert problems_of(t)
    try:
        m = load(t)
    except MachineError:
        return
    assert "\n" not in m.id


@pytest.mark.xfail(
    strict=True,
    reason='HALLAZGO: `run: "core.dns.domain_to_ipv4\\n"` pasa la forma (patrón con `$`); '
    "el transform queda con un salto de línea dentro",
)
def test_transform_id_with_trailing_newline_rejected() -> None:
    assert problems_of(steps_yaml("run: " + NL.format("core.dns.domain_to_ipv4")))


@pytest.mark.xfail(
    strict=True,
    reason='HALLAZGO: `input: "rastro.Domain\\n"` pasa la forma (patrón con `$`)',
)
def test_input_type_with_trailing_newline_rejected() -> None:
    assert problems_of(BASE.replace("input: rastro.Domain", "input: " + NL.format("rastro.Domain")))


@pytest.mark.xfail(
    strict=True,
    reason='HALLAZGO: `filter.type: "rastro.Domain\\n"` pasa la forma (patrón con `$`)',
)
def test_filter_type_with_trailing_newline_rejected() -> None:
    assert problems_of(steps_yaml("filter: {type: " + NL.format("rastro.Domain") + "}"))
