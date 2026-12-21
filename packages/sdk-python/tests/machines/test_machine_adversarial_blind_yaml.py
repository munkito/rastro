"""Adversariales a ciegas: YAML hostil contra `load_machine` y `safe_yaml` (F5-03, E2)."""

from __future__ import annotations

import time

import pytest
from blind_helpers import BASE, codes, load, problems_of

from rastro_sdk.machines.load import load_machine
from rastro_sdk.machines.model import MAX_MACHINE_BYTES, MachineError
from rastro_sdk.safe_yaml import SafeYamlError, check_shape, parse_with_marks, safe_load


def _only(text: str | bytes, code: str, source: str = "core") -> None:
    cs = codes(text, source)
    assert code in cs, cs


def test_billion_laughs_is_alias() -> None:
    lol = "a: &a [x, x]\n" + "".join(
        f"{c}: &{c} [*{p}, *{p}]\n" for p, c in zip("abcdefgh", "bcdefghi", strict=True)
    )
    _only(BASE + lol, "yaml_alias")


def test_anchor_without_use_is_harmless() -> None:
    # Ambiguo en el contrato («sin alias»): un ancla sin uso no expande nada. Vale rechazarla
    # (`yaml_alias`) o cargarla igual que la machine sin ancla; lo que no vale es otra cosa.
    t = BASE.replace("display_name: Prueba", "display_name: &x Prueba")
    cs = codes(t)
    if cs:
        assert "yaml_alias" in cs
    else:
        assert load(t).display_name == "Prueba"


def test_alias_use_rejected() -> None:
    t = BASE.replace("display_name: Prueba", "display_name: &n P") + "    name: *n\n"
    _only(t, "yaml_alias")


def test_merge_key_rejected() -> None:
    t = BASE.replace("  - run:", "  - <<: {run: core.dns.domain_to_ipv4}\n    run:")
    cs = codes(t)
    assert cs and "ok" not in cs


@pytest.mark.parametrize(
    "tag",
    [
        "!!python/object:os.system",
        "!!python/name:os.system",
        "!!binary",
        "!custom",
        "!!set",
        "!!omap",
    ],
)
def test_tags_never_produce_a_machine(tag: str) -> None:
    t = BASE.replace("display_name: Prueba", f"display_name: {tag} Prueba")
    with pytest.raises(MachineError) as ei:
        load(t)
    assert ei.value.problems


@pytest.mark.xfail(
    strict=True,
    reason="HALLAZGO: `display_name: !!timestamp Prueba` lanza AttributeError desde PyYAML "
    "en vez de un MachineError (yaml_syntax)",
)
def test_explicit_timestamp_tag_with_garbage_is_machine_error() -> None:
    with pytest.raises(MachineError):
        load(BASE.replace("display_name: Prueba", "display_name: !!timestamp Prueba"))


def test_python_tag_does_not_execute(tmp_path: object) -> None:
    import pathlib

    marker = pathlib.Path(str(tmp_path)) / "pwn"
    t = BASE + f"x: !!python/object/apply:pathlib.Path.touch [{marker!s}]\n"
    # un `Path.touch` sin instancia no hace nada útil, pero el cargador seguro ni debe intentarlo
    problems_of(t)
    assert not marker.exists()


def test_non_string_keys() -> None:
    for k in ("1", "true", "null", "1.5", "[a]", "? {a: b}\n:"):
        t = BASE + f"{k}: 1\n"
        try:
            ps = problems_of(t)
        except Exception as e:
            pytest.fail(f"clave {k!r}: lanzó {type(e).__name__} en vez de MachineError")
        assert ps, k


def test_duplicate_key_top_and_nested() -> None:
    _only(BASE + "input: rastro.IPv4Address\n", "duplicate_key")
    t = BASE.replace(
        "  - run: core.dns.domain_to_ipv4",
        "  - run: core.dns.domain_to_ipv4\n    run: core.dns.domain_to_mx",
    )
    _only(t, "duplicate_key")


def test_duplicate_key_reports_second_occurrence_line() -> None:
    ps = [p for p in problems_of(BASE + "input: rastro.IPv4Address\n") if p.code == "duplicate_key"]
    assert ps and ps[0].line == BASE.count("\n") + 1


def _nest(n: int) -> str:
    return "a: " + "[" * n + "]" * n + "\n"


@pytest.mark.parametrize("n", [62, 63])  # el mapa raíz cuenta como un nivel: 1 + 63 = 64
def test_nesting_at_limit_not_depth_error(n: int) -> None:
    assert "yaml_depth" not in codes(BASE.replace("steps:", _nest(n) + "steps:"))


@pytest.mark.parametrize("n", [64, 65, 100, 5000, 30000])
def test_nesting_over_limit(n: int) -> None:
    t0 = time.perf_counter()
    _only(BASE + _nest(n), "yaml_depth")
    assert time.perf_counter() - t0 < 2


def test_nesting_block_style_deep() -> None:
    t = BASE + "d:\n" + "".join("  " * (i + 1) + "k:\n" for i in range(200)) + "  " * 201 + "v\n"
    _only(t, "yaml_depth")


def test_depth_boundary_in_safe_yaml_directly() -> None:
    safe_load("[" * 64 + "]" * 64, max_depth=64)
    with pytest.raises(SafeYamlError) as ei:
        safe_load("[" * 65 + "]" * 65, max_depth=64)
    assert ei.value.code == "yaml_depth"


def test_deep_nesting_in_safe_yaml_directly() -> None:
    with pytest.raises(SafeYamlError) as ei:
        safe_load("[" * 500 + "]" * 500, max_depth=64)
    assert ei.value.code == "yaml_depth"
    assert ei.value.line >= 1


def _pad(total: int) -> bytes:
    head = BASE + "description: "
    body = "x" * (total - len(head.encode()) - 1) + "\n"
    return (head + body).encode()


def test_size_cap_edges() -> None:
    assert MAX_MACHINE_BYTES == 64 * 1024
    ok = _pad(MAX_MACHINE_BYTES)
    assert len(ok) == MAX_MACHINE_BYTES
    assert "too_large" not in codes(ok)
    over = ok + b"\n"
    assert len(over) == MAX_MACHINE_BYTES + 1
    _only(over, "too_large")


def test_size_cap_huge_is_fast() -> None:
    t0 = time.perf_counter()
    _only(b"a: " + b"x" * (50 * 1024 * 1024), "too_large")
    assert time.perf_counter() - t0 < 0.2


def test_size_counts_bytes_not_chars() -> None:
    t = (
        "id: core.m1\ndisplay_name: P\ninput: rastro.Domain\ndescription: "
        + "é" * 33000
        + "\nsteps: []\n"
    )
    assert len(t) < MAX_MACHINE_BYTES < len(t.encode())
    _only(t, "too_large")


def test_bom_utf8_is_accepted_or_clean_error() -> None:
    m = load(b"\xef\xbb\xbf" + BASE.encode())
    assert m.id == "core.m1"


def test_utf16_rejected_as_encoding() -> None:
    for enc in ("utf-16", "utf-16-le", "utf-16-be"):
        _only(BASE.encode(enc), "encoding")


def test_invalid_utf8_rejected() -> None:
    for raw in (b"\xff\xfe\xfa", b"\xc3\x28", b"\xed\xa0\x80", b"\xf8\x88\x80\x80\x80"):
        _only(BASE.encode() + b"description: " + raw + b"\n", "encoding")


def test_nul_byte_rejected_cleanly() -> None:
    for t in (BASE + "description: a\x00b\n", "\x00" + BASE):
        assert problems_of(t)


def test_crlf_equivalent_to_lf() -> None:
    a = load(BASE)
    b = load(BASE.replace("\n", "\r\n"))
    assert a.steps == b.steps and a.id == b.id


def test_crlf_line_numbers_match_lf() -> None:
    t = BASE + "zzz: 1\n"
    lf = [(p.line, p.code) for p in problems_of(t)]
    crlf = [(p.line, p.code) for p in problems_of(t.replace("\n", "\r\n"))]
    assert lf == crlf


def test_lone_cr_does_not_crash() -> None:
    problems_of(BASE.replace("\n", "\r"))


def test_multiple_documents_rejected() -> None:
    _only(BASE + "---\n" + BASE, "yaml_syntax")
    _only("---\n" + BASE + "...\n---\n", "yaml_syntax")


def test_explicit_single_document_markers_ok() -> None:
    assert load("---\n" + BASE + "...\n").id == "core.m1"


def test_very_long_scalar_does_not_echo_whole() -> None:
    t = BASE.replace("display_name: Prueba", "display_name: " + "A" * 60000)
    ps = problems_of(t)
    assert ps and all(len(p.message) <= 400 for p in ps), [len(p.message) for p in ps]


def test_hostile_value_echo_is_bounded() -> None:
    evil = "Z" * 5000
    t = BASE + f"{evil}: 1\n"
    for p in problems_of(t):
        assert len(p.message) <= 400 and len(p.path) <= 400, (p.code, len(p.message), len(p.path))


def test_empty_and_whitespace_only() -> None:
    for t in ("", "   \n", "\n\n", "# solo comentario\n", "null\n", "~\n"):
        ps = problems_of(t)
        assert ps and all(p.line >= 1 and p.col >= 1 for p in ps)


def test_root_is_scalar_or_list() -> None:
    for t in ("42\n", "hola\n", "- 1\n- 2\n", "[]\n", "true\n"):
        assert "wrong_type" in codes(t)


def test_check_shape_and_parse_with_marks_roundtrip() -> None:
    parsed = parse_with_marks(BASE)
    assert parsed is not None
    with pytest.raises(SafeYamlError) as ei:
        parse_with_marks("a: *x\n")
    assert ei.value.code in {"yaml_alias", "yaml_syntax"}
    with pytest.raises(SafeYamlError) as ei:
        parse_with_marks("a: 1\na: 2\n")
    assert ei.value.code == "duplicate_key" and ei.value.line == 2
    assert callable(check_shape)


def test_safe_yaml_error_has_position_in_range() -> None:
    for text, code in (("a: [\n", "yaml_syntax"), ("a: &x 1\nb: *x\n", "yaml_alias")):
        with pytest.raises(SafeYamlError) as ei:
            safe_load(text)
        e = ei.value
        assert e.code == code and 1 <= e.line <= text.count("\n") + 2 and e.col >= 1


def test_yaml_special_floats_and_ints_as_keys_values() -> None:
    for v in (".nan", ".inf", "-.inf", "0x10", "0o7", "1e400", "1_000", "0b1"):
        t = BASE + f"max_entities: {v}\n"
        t = t.replace(BASE, BASE)
        problems_of(BASE.replace("input:", f"max_entities: {v}\ninput:"))


def test_load_machine_never_raises_other_than_machine_error() -> None:
    nasty = [
        "{" * 100,
        "[" * 100,
        "a: |\n" + " " * 70000,
        "? |\n  x\n: y",
        "\ufeff\ufeff" + BASE,
        'a: "\\ud800"',
        "a: '\x07'",
        "%YAML 1.1\n---\n" + BASE,
        "%TAG ! tag:x,2000:\n---\n" + BASE,
        "a: !<tag:yaml.org,2002:python/object> {}",
    ]
    for t in nasty:
        try:
            load_machine(t, source="core")
        except MachineError as e:
            assert e.problems


@pytest.mark.xfail(
    strict=True,
    reason="HALLAZGO: safe_load acepta claves repetidas (devuelve la última); "
    "la arquitectura dice que el YAML seguro las rechaza (duplicate_key)",
)
def test_safe_load_rejects_duplicate_keys() -> None:
    with pytest.raises(SafeYamlError) as ei:
        safe_load("a: 1\na: 2\n")
    assert ei.value.code == "duplicate_key"


@pytest.mark.xfail(
    strict=True,
    reason="HALLAZGO: safe_load expande la clave de fusión `<<` y acepta claves no textuales "
    "(1, true); parse_with_marks sí las rechaza (yaml_syntax)",
)
@pytest.mark.parametrize("text", ["c:\n  <<: {b: 2}\n", "1: a\n", "true: a\n"])
def test_safe_load_rejects_merge_and_non_string_keys(text: str) -> None:
    with pytest.raises(SafeYamlError):
        safe_load(text)


def test_parse_with_marks_rejects_merge_and_non_string_keys() -> None:
    for text in ("c:\n  <<: {b: 2}\n", "1: a\n", "[1]: a\n", "true: a\n"):
        with pytest.raises(SafeYamlError):
            parse_with_marks(text)


def test_timestamp_scalars_are_wrong_type_not_crash() -> None:
    for v in ("2020-01-01", "2020-01-01 10:00:00", "2020-01-01T10:00:00Z"):
        ps = problems_of(BASE.replace("display_name: Prueba", f"display_name: {v}"))
        assert any(p.code == "wrong_type" for p in ps), (v, ps)
