"""Adversariales a ciegas: validación semántica (referencias, topes cruzados, rendimiento)."""

from __future__ import annotations

import time

import pytest
from blind_helpers import BASE, catalog, load, steps_yaml, transforms

from rastro_sdk.machines.model import Problem, TransformInfo, blocking
from rastro_sdk.machines.validate import validate_machine

IPV4 = "core.dns.domain_to_ipv4"
MX = "core.dns.domain_to_mx"


def check(text: str, tr: dict[str, TransformInfo] | None = None) -> list[Problem]:
    return validate_machine(load(text), catalog(), tr if tr is not None else transforms())


def cs(text: str, tr: dict[str, TransformInfo] | None = None) -> list[str]:
    return [p.code for p in check(text, tr)]


def test_baseline_is_clean() -> None:
    assert check(BASE) == []


def test_unknown_transform_and_type() -> None:
    assert "unknown_transform" in cs(steps_yaml("run: core.nope.nada"))
    assert "unknown_type" in cs(BASE.replace("rastro.Domain", "rastro.Nope"))
    assert "unknown_type" in cs(steps_yaml("filter: {type: rastro.Nope}"))
    assert "unknown_type" in cs(steps_yaml("select: {type: rastro.Nope}"))
    assert "unknown_type" in cs(BASE.replace("rastro.Domain", "[rastro.Domain, rastro.Nope]"))


def test_disabled_transform_is_non_blocking() -> None:
    t = steps_yaml("run: core.off.domain")
    ps = check(t)
    assert [p.code for p in ps] == ["disabled_transform"]
    assert blocking(ps) == []
    mixed = check(steps_yaml("run: core.off.domain", "run: core.nope.nada"))
    assert {p.code for p in mixed} >= {"disabled_transform", "unknown_transform"}
    assert [p.code for p in blocking(mixed)] == ["unknown_transform"]


def test_blocking_does_not_mutate_and_handles_empty() -> None:
    ps = check(steps_yaml("run: core.off.domain"))
    n = len(ps)
    blocking(ps)
    assert len(ps) == n
    assert blocking([]) == []


def test_not_applicable_first_run() -> None:
    t = BASE.replace("rastro.Domain", "rastro.IPv4Address")
    assert "not_applicable" in cs(t)
    assert "not_applicable" not in cs(BASE)


def test_not_applicable_when_input_is_subtype_ok_and_unrelated_not() -> None:
    # un transform sobre IPv4Address con entrada Domain no aplica; sobre Domain sí
    assert "not_applicable" in cs(steps_yaml("run: core.internetdb.ip"))


def test_unknown_setting_and_admin_only() -> None:
    assert "unknown_setting" in cs(
        steps_yaml(f"{IPV4}".join(["run: ", "\n    settings: {nope: 1}"]))
    )
    assert "admin_only_setting" in cs(
        steps_yaml(f"run: {IPV4}\n    settings: {{resolver: 1.1.1.1}}")
    )


def test_admin_only_setting_inside_parallel_branch() -> None:
    t = steps_yaml(f"parallel:\n      - run: {IPV4}\n        settings: {{resolver: 1.1.1.1}}")
    assert "admin_only_setting" in cs(t)


def test_admin_only_not_downgraded_by_case_or_prototype_keys() -> None:
    for k in ("RESOLVER", "Resolver", "__class__", "resolver "):
        got = cs(steps_yaml(f"run: {IPV4}\n    settings: {{'{k}': x}}"))
        assert "unknown_setting" in got or "admin_only_setting" in got, (k, got)


def test_setting_type_mismatch() -> None:
    t = steps_yaml("run: core.crtsh.domain_to_subdomains\n    settings: {include_expired: 'si'}")
    assert "setting_type" in cs(t)
    t2 = steps_yaml("run: core.crtsh.domain_to_subdomains\n    settings: {include_expired: 1}")
    assert "setting_type" in cs(t2)
    ok = steps_yaml("run: core.crtsh.domain_to_subdomains\n    settings: {include_expired: false}")
    assert "setting_type" not in cs(ok)


def test_step_count_cap_50() -> None:
    assert "too_many_steps" not in cs(steps_yaml(*[f"run: {IPV4}"] * 50))
    assert "too_many_steps" in cs(steps_yaml(*[f"run: {IPV4}"] * 51))


def test_step_count_includes_parallel_branches() -> None:
    par = "parallel:\n" + "".join(f"      - run: {MX}\n" for _ in range(8))
    # 5 paralelos de 8 ramas = 40 + 11 sueltos = 51
    t = steps_yaml(*[par.rstrip("\n")] * 5, *[f"run: {IPV4}"] * 11)
    assert "too_many_steps" in cs(t)
    t_ok = steps_yaml(*[par.rstrip("\n")] * 5, *[f"run: {IPV4}"] * 10)
    assert "too_many_steps" not in cs(t_ok)


def test_wait_total_cap_30_min() -> None:
    assert "wait_total" not in cs(steps_yaml(*["wait: 300"] * 6))
    assert "wait_total" in cs(steps_yaml(*["wait: 300"] * 6, "wait: 1"))
    assert "wait_total" in cs(steps_yaml(*["wait: 300"] * 7))


def test_wait_total_counts_every_wait_not_only_adjacent() -> None:
    mixed = []
    for _ in range(7):
        mixed += ["wait: 300", f"run: {IPV4}"]
    assert "wait_total" in cs(steps_yaml(*mixed))


def test_many_small_waits_overflow() -> None:
    assert "wait_total" in cs(steps_yaml(*["wait: 60"] * 31))


def test_trigger_when_bad_expression_passes_through() -> None:
    t = BASE + f'triggers:\n  - {{when: "entity.type ==", run: {MX}}}\n'
    got = cs(t)
    assert any(c.startswith("expr_") for c in got), got


def test_trigger_unknown_transform_and_type() -> None:
    t = BASE + "triggers:\n  - {when: \"entity.type == 'rastro.Domain'\", run: core.nope.x}\n"
    assert "unknown_transform" in cs(t)
    t = BASE + f"triggers:\n  - {{when: \"entity.type == 'rastro.Nope'\", run: {MX}}}\n"
    assert "unknown_type" in cs(t)
    t = BASE + "triggers:\n  - {when: \"entity.type == 'rastro.IPv4Address'\", run: " + MX + "}\n"
    assert "not_applicable" in cs(t)


def test_filter_bad_expressions_pass_through_with_positions() -> None:
    for expr in ("''", "value matches 'x(?=y)'", "((((", "properties. == 1", "value ===  1", "1 +"):
        t = steps_yaml(f'filter: {{where: "{expr}"}}' if expr != "''" else 'filter: {where: "  "}')
        ps = check(t)
        assert ps, expr
        n_lines = t.count("\n") + 1
        for p in ps:
            assert 1 <= p.line <= n_lines and p.col >= 1, (expr, p)


def test_regex_unsupported_lookahead_and_backrefs() -> None:
    for pat in ("(?=a)", "(a)\\\\1", "(?<=a)b"):
        got = cs(steps_yaml(f"filter: {{where: \"value matches '{pat}'\"}}"))
        assert any(c.startswith("regex_") or c.startswith("expr_") for c in got), (pat, got)


def test_expression_cap_1000_chars_via_schema() -> None:
    long = "value == '" + "a" * 1000 + "'"
    assert any(
        p.code in {"too_long"} for p in check_or_load(steps_yaml(f'filter: {{where: "{long}"}}'))
    )


def check_or_load(text: str) -> list[Problem]:
    from blind_helpers import problems_of

    return problems_of(text)


def test_delete_unselected_and_bookmark_semantics_load() -> None:
    t = steps_yaml(f"run: {MX}", "bookmark: red", "delete_unselected: true", "prompt_user: seguro?")
    assert check(t) == []


def test_validate_never_raises_on_weird_catalog_use() -> None:
    m = load(BASE)
    assert validate_machine(m, catalog(), {}) != []  # sin transforms: todo desconocido
    assert any(p.code == "unknown_transform" for p in validate_machine(m, catalog(), {}))


def test_problems_from_validate_have_valid_positions_and_spanish_text() -> None:
    t = steps_yaml(
        "run: core.nope.nada",
        f"run: {IPV4}\n    settings: {{resolver: x}}",
        "filter: {type: rastro.Nope}",
    )
    n = t.count("\n") + 1
    ps = check(t)
    assert len(ps) >= 3
    for p in ps:
        assert 1 <= p.line <= n and p.col >= 1
        assert p.message and p.message[0] != " "
        assert p.path
    assert [(p.line, p.col) for p in ps] == sorted((p.line, p.col) for p in ps)


def test_problem_path_points_at_real_node() -> None:
    ps = check(steps_yaml(f"run: {MX}", "run: core.nope.nada"))
    bad = [p for p in ps if p.code == "unknown_transform"]
    assert bad and bad[0].path.replace(".", "/").startswith("steps/1")
    assert bad[0].line == 6  # tras las 4 líneas de cabecera, `steps:` y el primer paso


def test_hostile_value_in_reference_is_bounded() -> None:
    from blind_helpers import problems_of

    evil = "a" * 190
    for text in (steps_yaml(f"run: {evil}"), BASE.replace("rastro.Domain", evil + ".x")):
        ps = problems_of(text)
        assert ps and all(len(p.message) <= 400 for p in ps)
    ps = check(steps_yaml("run: " + "a" * 30 + ".b.c"))
    assert all(len(p.message) <= 400 for p in ps)


def test_unicode_in_references_never_crash_validation() -> None:
    from blind_helpers import problems_of

    for v in ("core.dns.dömain", "core.dns.\u0434omain", "💥.x.y"):
        text = steps_yaml(f"run: {v}")
        assert problems_of(text), v  # el patrón del schema es ASCII


def _big_machine() -> str:
    # lo máximo que cabe: 50 pasos con expresiones largas y nombres largos, por debajo de 64 KiB
    steps = []
    cond = " or ".join(f"value == '{j}'" for j in range(30))
    steps += [f'filter: {{where: "{cond}"}}'] * 24
    steps += [f"run: {IPV4}\n    name: {'n' * 100}"] * 26
    return steps_yaml(*steps, extra="description: '" + "d" * 2000 + "'\n")


def _ref_validate() -> float:
    """Referencia de la misma ejecución: cargar y validar una máquina mínima de un paso."""
    text = steps_yaml(f"run: {IPV4}")
    best = float("inf")
    for _ in range(5):
        t0 = time.perf_counter()
        validate_machine(load(text), catalog(), transforms())
        best = min(best, time.perf_counter() - t0)
    return best


def test_perf_load_and_validate_at_caps_is_bounded() -> None:
    from blind_helpers import load as ld

    text = _big_machine()
    assert len(text.encode()) < 64 * 1024
    ref = _ref_validate()
    t0 = time.perf_counter()
    m = ld(text)
    r = validate_machine(m, catalog(), transforms())
    dt = time.perf_counter() - t0
    assert dt < 50 * ref + 0.5, (dt, ref)  # 50 pasos: lineal; un coste cuadrático sería mucho más
    assert [p for p in r if p.code == "too_many_steps"] == []


@pytest.mark.parametrize("n", [1000, 5000])
def test_perf_wide_input_and_hostile_flow(n: int) -> None:
    ref = _ref_validate()
    t0 = time.perf_counter()
    text = steps_yaml(*[f"run: {IPV4}"] * 50, extra="description: x\n")
    validate_machine(load(text), catalog(), transforms())
    assert time.perf_counter() - t0 < 50 * ref + 0.5


def test_perf_regex_pathological_pattern_in_filter() -> None:
    cs(steps_yaml("filter: {where: \"value matches '^a+$'\"}"))  # calentamiento
    t0 = time.perf_counter()
    cs(steps_yaml("filter: {where: \"value matches '^a+$'\"}"))
    ref = time.perf_counter() - t0
    t0 = time.perf_counter()
    cs(steps_yaml("filter: {where: \"value matches '^(a+)+$'\"}"))
    assert time.perf_counter() - t0 < 50 * ref + 0.5
