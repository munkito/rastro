"""Fuzz con semilla del tokenizador y el analizador: 10.000 entradas, ninguna lanza algo que no
sea `ExprError` ni tarda 10 ms o más (F5-PLAN §1.3)."""

import random
import sys
import time

from rastro_sdk.machines.expr_eval import EntityView, evaluate
from rastro_sdk.machines.expr_lex import MAX_CHARS, ExprError
from rastro_sdk.machines.expr_parse import parse

SEED = 20261221
CASES = 10_000
# Con la cobertura activa (traza por línea) todo va unas 5 veces más lento.
LIMIT = 0.010 * (5 if sys.gettrace() is not None else 1)

ALPHABET = "abcdefghijklmnopqrstuvwxyz_.0123456789 '\"\\()[],=!<>-+*?^$|{}\t\nñé東🦊\x00"
WORDS = [
    "value", "entity.type", "entity.bookmark", "entity.ip_scope", "properties.port",
    "properties.", "entity", "and", "or", "not", "in", "contains", "startswith", "endswith",
    "matches", "true", "false", "null", "==", "!=", "<", "<=", ">", ">=", "(", ")", "[", "]",
    ",", "'a'", '"b"', "'^(a+)+$'", "'.{250}'", "'(?=x)'", "'[z-a]'", "42", "-1.5", "1.",
    "'", "\\", "=", "!",
]  # fmt: skip
VIEW = EntityView("core.IPv4Address", "10.0.0.1", {"port": 443}, "red")


def soup(rng: random.Random) -> str:
    return rng.choice([" ", "", "  "]).join(rng.choice(WORDS) for _ in range(rng.randint(0, 80)))


def chars(rng: random.Random) -> str:
    return "".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, MAX_CHARS + 50)))


def near_caps(rng: random.Random) -> str:
    n = rng.randint(28, 36)
    return rng.choice(
        [
            "(" * n + "value" + ")" * n,
            "not " * n + "value",
            "value in [" + ", ".join(str(i) for i in range(rng.randint(60, 70))) + "]",
            " or ".join(["value == 1"] * rng.randint(60, 70)),
            "value matches '" + "a" * rng.randint(500, 520) + "'",
            "'" + "x" * rng.randint(990, 1010) + "' == value",
            "value matches '" + "(a|b)" * rng.randint(40, 120) + "'",
        ]
    )


def test_fuzz_parse_and_evaluate() -> None:
    rng = random.Random(SEED)  # noqa: S311 - fuzz reproducible, no criptografía
    gens = [soup, chars, near_caps]
    parse("value matches '^a$' and value == 1")  # calienta imports y RE2
    worst, ok = 0.0, 0
    for _ in range(CASES):
        text = rng.choice(gens)(rng)
        start = time.perf_counter()
        try:
            node = parse(text)
        except ExprError as exc:
            assert 0 <= exc.pos <= len(text), text
        else:
            ok += 1
            assert evaluate(node, VIEW) in (True, False)
        worst = max(worst, time.perf_counter() - start)
    assert worst < LIMIT, f"la entrada más lenta tardó {worst * 1000:.1f} ms"
    assert ok > 100  # el fuzz también llega a expresiones válidas
