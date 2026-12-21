"""Fuzz con semilla del tokenizador y el analizador: 10.000 entradas, ninguna lanza algo que no
sea `ExprError` ni se dispara en tiempo (F5-PLAN §1.3).

El tiempo se mide relativo a una referencia de la misma ejecución, y un caso lento se repite antes
de darlo por malo (ver `machines_timing`): un umbral absoluto de 10 ms fallaba en la CI."""

import random
import time

from machines_timing import best_of, limit

from rastro_sdk.machines.expr_eval import EntityView, evaluate
from rastro_sdk.machines.expr_lex import MAX_CHARS, ExprError
from rastro_sdk.machines.expr_parse import parse

SEED = 20261221
CASES = 10_000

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


def _run(text: str) -> bool:
    """Analiza y evalúa; devuelve si la expresión era válida."""
    try:
        node = parse(text)
    except ExprError as exc:
        assert 0 <= exc.pos <= len(text), text
        return False
    assert evaluate(node, VIEW) in (True, False)
    return True


def test_fuzz_parse_and_evaluate() -> None:
    rng = random.Random(SEED)  # noqa: S311 - fuzz reproducible, no criptografía
    gens = [soup, chars, near_caps]
    parse("value matches '^a$' and value == 1")  # calienta imports y RE2
    cap = limit()
    slow: list[str] = []
    ok = 0
    for _ in range(CASES):
        text = rng.choice(gens)(rng)
        start = time.perf_counter()
        ok += _run(text)
        if time.perf_counter() - start >= cap:
            slow.append(text)
    # un caso lento se repite: solo es malo si lo es en la mejor de varias medidas
    worst = max((best_of(lambda t=t: _run(t)) for t in slow), default=0.0)
    assert worst < cap, (
        f"la entrada más lenta tardó {worst * 1000:.1f} ms (límite {cap * 1000:.1f} ms)"
    )
    assert ok > 100  # el fuzz también llega a expresiones válidas
