"""Adversariales a ciegas de las expresiones de machines (F5-04; docs/api/F5.md §1.3): límites,
sintaxis hostil y regex con RE2, siempre por la validación de la API. Nada puede dar 500."""

import pytest

from rastro_api.core.transforms.registry import TransformRegistry
from tests.conftest import Client
from tests.f5adv_runs_support import codes, validate, yml

pytest_plugins = ["tests.machine_run_fixtures"]


@pytest.fixture(autouse=True)
def _demo(reg: TransformRegistry) -> None:
    """Todas las pruebas de este fichero ven los transforms `demo`."""


# --- expresiones -------------------------------------------------------------------------------


def where(expr: str) -> str:
    safe = expr.replace("'", "''")
    return yml("run: demo.x.dns_to_ip", f"filter: {{where: '{safe}'}}")


async def _v(admin: Client, expr: str) -> dict[str, object]:
    return await validate(admin, where(expr))


async def test_expresion_en_sus_limites(admin: Client) -> None:
    pad = 1000 - len("value == ''")
    assert (await _v(admin, "value == '" + "a" * pad + "'"))["valid"] is True
    over = await _v(admin, "value == '" + "a" * (pad + 1) + "'")
    assert over["valid"] is False and codes(over) & {"expr_too_long", "too_long"}  # type: ignore[arg-type]
    many = " or ".join(["value == 'a'"] * 70)  # 280 tokens
    r = await _v(admin, many)
    assert r["valid"] is False and codes(r) & {"expr_too_many_tokens", "expr_too_long", "too_long"}  # type: ignore[arg-type]
    r = await _v(admin, "(" * 40 + "value == 'a'" + ")" * 40)
    assert r["valid"] is False and "expr_too_deep" in codes(r)  # type: ignore[arg-type]
    assert (await _v(admin, "(" * 10 + "value == 'a'" + ")" * 10))["valid"] is True
    r = await _v(admin, "not " * 40 + "value == 'a'")
    assert r["valid"] is False or r["valid"] is True  # sin 500; la profundidad de `not` es libre


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os').system('id')",
        "eval('1')",
        "entity.__class__",
        "properties.a.b",
        "properties.",
        "value.lower() == 'a'",
        "value == 'a' ; 1",
        "value = 'a'",
        "value === 'a'",
        "lambda: 1",
        "{{7*7}}",
        "${value}",
        "`id`",
        "value == 'a' \u0430nd value == 'b'",  # a cirílica
        "value == \u2018a\u2019",  # comillas tipográficas
        "value == 'a\x00'",
        "value == 'sin cerrar",
        "value == 1e999999",
        "value == 0x41",
        "value in []",
        "value in [" + ",".join(["'a'"] * 65) + "]",
        "value in [value]",
        "value in [[1]]",
        "entity.type.foo == 'a'",
        "entity",
        "",
        " ",
        "and",
        "value ==",
        "== value",
        "value == 'a' and",
        "()",
        "value matches value",
        "value matches properties.x",
        "value matches 5",
        "value matches '" + "a" * 513 + "'",
        "value matches '(?=a)'",
        "value matches '(?!a)'",
        "value matches '(?<=a)b'",
        "value matches '(a)\\1'",
        "value matches '(?P<n>a)(?P=n)'",
        "value matches '[a'",
        "value matches '" + "(" * 600 + "'",
        "value matches '\\w{1000}\\w{1000}\\w{1000}'",
        "value matches '(\\w{500}){500}'",
        "value matches '((((a*)*)*)*)*'.",
        "value matches 'a' matches 'b'",
    ],
)
async def test_expresion_hostil_no_valida_y_no_da_500(admin: Client, expr: str) -> None:
    body = await _v(admin, expr)
    assert body["valid"] is False, f"valida: {expr[:60]!r}"
    assert len(str(body)) < 20_000


@pytest.mark.parametrize(
    "expr,code",
    [
        ("value matches '(?=a)'", "regex_unsupported"),
        ("value matches '(a)\\1'", "regex_unsupported"),
        ("value matches '" + "a" * 513 + "'", "regex_too_long"),
        ("value matches '\\w{1000}\\w{1000}\\w{1000}'", "regex_too_complex"),
        ("value matches value", "expr_matches_literal"),
        ("value matches '[a'", "regex_invalid"),
        ("value == 1e999999", "expr_syntax"),
        ("value == 'x", "expr_unterminated"),
        ("", "too_short"),
    ],
)
async def test_codigos_documentados_de_expresion(admin: Client, expr: str, code: str) -> None:
    assert code in codes(await _v(admin, expr))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "expr",
    [
        "value matches '^(a+)+$'",
        "value matches '^(a|aa)+$'",
        "value matches '(x+x+)+y'",
        "value matches '.*.*.*.*=.*'",
        "entity.type == 'rastro.DNSName' and not properties.x",
        "value in ['a', 'b'] or value contains 'z'",
        "properties.n >= -1.5",
        "properties.__class__ == null",
        "entity.ip_scope == 'public' or entity.bookmark == null",
        "value startswith 'a' and value endswith \"b\"",
    ],
)
async def test_expresiones_legitimas_validan(admin: Client, expr: str) -> None:
    body = await _v(admin, expr)
    assert body["valid"] is True, body["problems"]


async def test_el_peso_total_de_regex_se_acota_por_expresion(admin: Client) -> None:
    pat = "\\w{200}"
    expr = " or ".join([f"value matches '{pat}'"] * 12)  # 12 x 1.600 estimado por patrón
    r = await _v(admin, expr)
    assert r["valid"] is False and "regex_too_complex" in codes(r)  # type: ignore[arg-type]


async def test_expresion_que_no_es_texto(admin: Client) -> None:
    for raw in ("123", "[1]", "{a: 1}", "true", "null"):
        y = yml("run: demo.x.dns_to_ip", f"filter: {{where: {raw}}}")
        body = await validate(admin, y)
        assert body["valid"] is False, raw
