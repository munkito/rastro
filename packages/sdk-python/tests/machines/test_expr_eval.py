"""Evaluador con semántica total y tope de coste (F5 · E1)."""

import math
import time
from typing import Any

import pytest

from rastro_sdk.machines.expr_eval import MAX_COST, EntityView, evaluate, ip_scope
from rastro_sdk.machines.expr_lex import ExprCostExceeded, ExprError
from rastro_sdk.machines.expr_parse import Cmp, ListLit, Lit, Not, Or, Path, parse

PROPS: dict[str, Any] = {
    "port": 443,
    "ratio": 0.5,
    "open": True,
    "closed": False,
    "name": "Ñandú",
    "tags": ["web", "tls", 1],
    "nested": [["x"]],
    "obj": {"a": 1},
    "nan": math.nan,
    "empty": "",
    "nothing": None,
}
VIEW = EntityView("core.IPv4Address", "10.0.0.7", PROPS, "red")


def ev(text: str, view: EntityView = VIEW) -> bool:
    return evaluate(parse(text), view)


TRUE_CASES = [
    # igualdad: `1` y `1.0` son iguales; los booleanos no son números
    "1 == 1.0",
    "properties.port == 443.0",
    "'a' == 'a'",
    "null == null",
    "properties.missing == null",
    "properties.nothing == null",
    "properties.open == true",
    "properties.closed == false",
    "properties.tags == ['web', 'tls', 1.0]",
    "['a', null] == ['a', null]",
    # `!=` es la negación de `==`
    "'a' != 1",
    "true != 1",
    "value != null",
    "'\u00e9' != 'e\u0301'",  # NFC frente a NFD: se compara tal cual
    "'a' != 'A'",
    "[1] != [1, 2]",
    # orden: números con números, texto con texto (por punto de código)
    "2 < 3",
    "2 < 2.5",
    "-1 <= -1.0",
    "3 > 2",
    "3 >= 3",
    "'a' < 'b'",
    "'Z' < 'a'",
    "'ñ' > 'z'",
    "properties.port > 80",
    # in: lista o texto
    "'b' in ['a', 'b']",
    "1.0 in [1]",
    "null in [null]",
    "'ab' in 'xabx'",
    "'' in 'x'",
    "'web' in properties.tags",
    "1 in properties.tags",
    # texto
    "properties.name contains 'and'",
    "properties.name startswith 'Ñ'",
    "properties.name endswith 'dú'",
    "'' startswith ''",
    "value matches '^10\\.'",
    "properties.name matches 'ñ?and'",
    # lógica
    "properties.open",
    "not properties.closed",
    "not properties.missing",
    "not 1",
    "properties.closed or properties.open",
    "properties.open and not properties.closed",
    "(value == '10.0.0.7') == true",
    # rutas
    "value == '10.0.0.7'",
    "entity.type == 'core.IPv4Address'",
    "entity.bookmark == 'red'",
    "entity.ip_scope == 'private'",
]

FALSE_CASES = [
    "true == 1",
    "false == 0",
    "'1' == 1",
    "null == 0",
    "null == ''",
    "'\u00e9' == 'e\u0301'",
    "properties.empty == null",
    "properties.obj == properties.obj",
    "properties.nan == properties.nan",
    "properties.nested == properties.nested",
    "[1] == [true]",
    "[1, 2] == [1]",
    "properties.missing != null",
    # orden con null, tipos mezclados, booleanos o listas: siempre falso
    "null < 1",
    "1 < null",
    "null <= null",
    "'a' < 1",
    "1 >= '1'",
    "false < true",
    "true >= true",
    "[1] < [2]",
    "properties.nan < 1",
    "properties.nan >= properties.nan",
    # in
    "true in [1]",
    "1 in '1'",
    "'a' in null",
    "'a' in 5",
    "['a'] in ['a']",
    "'x' in properties.nested",
    # texto solo con texto
    "properties.tags contains 'web'",
    "'abc' contains 1",
    "null contains 'a'",
    "123 startswith '1'",
    "'abc' endswith null",
    "properties.port matches '4'",
    "'ABC' contains 'b'",
    # lógica: un término suelto solo es verdadero si es `true`
    "1",
    "'true'",
    "null",
    "properties.missing",
    "[true]",
    "properties.open and properties.closed",
    "properties.closed or properties.missing",
    "not properties.open",
]


@pytest.mark.parametrize("text", TRUE_CASES)
def test_true(text: str) -> None:
    assert ev(text) is True


@pytest.mark.parametrize("text", FALSE_CASES)
def test_false(text: str) -> None:
    assert ev(text) is False


def test_without_bookmark_or_properties() -> None:
    view = EntityView("core.Domain", "example.com")
    assert ev("entity.bookmark == null and entity.ip_scope == null", view)
    assert ev("properties.port == null", view)


def test_matches_skips_texts_over_the_catalog_cap() -> None:
    assert ev("value matches 'a'", EntityView("t", "a" * 8_192))
    assert not ev("value matches 'a'", EntityView("t", "a" * 8_193))


def test_hostile_regex_against_8192_chars_is_fast() -> None:
    expr = parse("value matches '^(a+)+$'")
    view = EntityView("t", "a" * 8_191 + "!")
    # Referencia de la misma ejecución: un patrón lineal y benigno sobre el mismo texto.
    benign = parse("value matches '^a+$'")
    start = time.perf_counter()
    evaluate(benign, view)
    ref = time.perf_counter() - start
    start = time.perf_counter()
    assert not evaluate(expr, view)
    assert time.perf_counter() - start < 20 * ref + 0.5


def test_hand_built_matches_without_compiled_regex_is_false() -> None:
    assert not evaluate(Cmp("matches", Path("value"), Lit("x")), EntityView("t", "x"))


def test_unknown_operator_or_path_in_a_hand_built_tree() -> None:
    assert not evaluate(Cmp("~", Lit(1), Lit(1)), VIEW)
    assert not evaluate(Cmp("~", Lit("a"), Lit("a")), VIEW)
    assert evaluate(Cmp("==", Path("entity.nope"), Lit(None)), VIEW)


def test_or_and_short_circuit() -> None:
    trace: list[str] = []

    class Spy(dict[str, Any]):
        def get(self, key: str, default: Any = None) -> Any:
            trace.append(key)
            return super().get(key, default)

    view = EntityView("t", "v", Spy(a=True, b=False))
    assert ev("properties.a or properties.b", view)
    assert not ev("properties.b and properties.a", view)
    assert trace == ["a", "b"]


def chain(n: int) -> Or:
    return Or(tuple(Lit(False) for _ in range(n)))


def test_cost_at_limit_and_above() -> None:
    # Un `or` de n literales visita n + 1 nodos.
    assert evaluate(chain(MAX_COST - 1), VIEW) is False
    with pytest.raises(ExprCostExceeded) as info:
        evaluate(chain(MAX_COST), VIEW)
    e = info.value
    assert isinstance(e, ExprError)
    assert e.code == "expr_cost"
    assert "2.000" in e.message


def test_list_elements_count_towards_the_cost() -> None:
    items = tuple(range(64))
    node = Cmp("in", Lit(1), ListLit(items))
    assert evaluate(node, VIEW, budget=3 + 64)
    with pytest.raises(ExprCostExceeded):
        evaluate(node, VIEW, budget=3 + 63)


def test_property_lists_count_towards_the_cost() -> None:
    view = EntityView("t", "v", {"big": list(range(5_000))})
    with pytest.raises(ExprCostExceeded):
        ev("-1 in properties.big", view)
    with pytest.raises(ExprCostExceeded):
        ev("properties.big == properties.big", view)
    assert ev("4999 in properties.big", EntityView("t", "v", {"big": list(range(1_000))})) is False


def test_deep_hand_built_tree_fails_with_cost_not_recursion() -> None:
    node: Any = Lit(True)
    for _ in range(5_000):
        node = Not(node)
    with pytest.raises(ExprCostExceeded) as info:
        evaluate(node, VIEW, budget=10**9)
    assert info.value.code == "expr_cost"


@pytest.mark.parametrize(
    ("value", "scope"),
    [
        ("8.8.8.8", "public"),
        ("2606:4700::1111", "public"),
        ("::ffff:8.8.8.8", "public"),
        ("10.0.0.1", "private"),
        ("172.16.5.4", "private"),
        ("192.168.1.1", "private"),
        ("fd12::1", "private"),
        ("::ffff:10.0.0.1", "private"),
        ("127.0.0.1", "loopback"),
        ("::1", "loopback"),
        ("::ffff:127.0.0.1", "loopback"),
        ("169.254.1.1", "link_local"),
        ("fe80::1", "link_local"),
        ("fe80::1%eth0", "link_local"),
        ("224.0.0.1", "multicast"),
        ("ff02::1", "multicast"),
        ("0.0.0.0", "reserved"),  # noqa: S104 - dato de prueba
        ("100.64.0.1", "reserved"),
        ("192.0.2.1", "reserved"),
        ("240.0.0.1", "reserved"),
        ("255.255.255.255", "reserved"),
        ("::", "reserved"),
        ("2001:db8::1", "reserved"),
        ("example.com", None),
        ("", None),
        ("10.0.0.0/8", None),
        (" 8.8.8.8", None),
        ("010.0.0.1", None),
        ("\u0661\u0660.\u0660.\u0660.\u0661", None),  # dígitos arábigos
        (167772161, None),
        (None, None),
    ],
)
def test_ip_scope(value: object, scope: str | None) -> None:
    assert ip_scope(value) == scope


def test_ip_scope_path_uses_the_value() -> None:
    assert ev("entity.ip_scope == 'public'", EntityView("core.IPv6Address", "2606:4700::1111"))
