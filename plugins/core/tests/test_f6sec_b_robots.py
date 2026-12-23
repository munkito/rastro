"""F6 seguridad (lote b): robots.txt hostil (F4, F6, F26). Entradas pequeñas que prueban que
cada tope se aplica: nada de CPU cuadrática ni memoria sin límite."""

import importlib.util
import time
import tracemalloc
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "transforms" / "_robots.py"
_SPEC = importlib.util.spec_from_file_location("f6sec_robots", _SRC)
assert _SPEC is not None and _SPEC.loader is not None
robots = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(robots)  # _robots.py no importa nada del paquete


def test_f6sec_f4_repeated_agents_do_not_multiply_rules() -> None:
    text = "User-agent: a\n" * 5000 + "Allow: /x\n" * 5000
    robots._parse("User-agent: a\nAllow: /x\n" * 5000)  # calentamiento
    t0 = time.perf_counter()
    robots._parse("User-agent: a\nAllow: /x\n" * 5000)  # referencia: mismas líneas sin agrupar
    ref = time.perf_counter() - t0
    tracemalloc.start()
    try:
        t0 = time.perf_counter()
        groups = robots._parse(text)
        elapsed = time.perf_counter() - t0
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert elapsed < 20 * ref + 0.5, (elapsed, ref)
    assert peak < 5 * 1024 * 1024
    assert sum(len(rules) for _, rules in groups) <= robots.MAX_RULES
    assert all(len(agents) <= robots.MAX_AGENTS_PER_GROUP for agents, _ in groups)


def test_f6sec_f6_agent_only_file_is_linear_and_capped() -> None:
    text = "".join(f"user-agent: bot{i}\n" for i in range(60_000))
    # Referencia de la misma ejecución: el mismo nº de líneas, pero con un solo agente repetido.
    t0 = time.perf_counter()
    robots._parse("User-agent: a\n" * 60_000)
    ref = time.perf_counter() - t0
    t0 = time.perf_counter()
    groups = robots._parse(text)
    assert time.perf_counter() - t0 < 20 * ref + 0.5
    assert sum(len(agents) for agents, _ in groups) <= robots.MAX_AGENT_LINES


def test_f6sec_f6_text_is_truncated() -> None:
    pad = "# " + "x" * 100 + "\n"
    text = pad * (robots.MAX_ROBOTS_CHARS // len(pad) + 10) + "User-agent: *\nDisallow: /\n"
    assert robots.allowed(text, "Rastro", "https://h.test/p") is True  # la regla quedó fuera


def test_f6sec_f26_long_path_and_wildcard_rules_are_bounded() -> None:
    needle = "a" * 49 + "b" + "a" * 49
    text = "User-agent: *\n" + f"Disallow: /*{needle}\n" * 2000
    url = "https://h.test/" + "a" * 29_000
    # Referencia de la misma ejecución: mismas reglas y URL sin comodín (comparación de prefijo).
    plain = "User-agent: *\n" + f"Disallow: /{needle}\n" * 2000
    t0 = time.perf_counter()
    robots.allowed(plain, "Rastro", url)
    ref = time.perf_counter() - t0
    t0 = time.perf_counter()
    assert robots.allowed(text, "Rastro", url) is True
    assert time.perf_counter() - t0 < 50 * ref + 0.5


def test_f6sec_f26_budget_exhaustion_keeps_earlier_rules() -> None:
    text = "User-agent: *\nDisallow: /privado\n" + "Disallow: /*zzz*yyy*xxx\n" * 5000
    assert robots.allowed(text, "Rastro", "https://h.test/privado/x") is False
    assert robots.allowed(text, "Rastro", "https://h.test/otro") is True


def test_f6sec_semantics_unchanged() -> None:
    text = (
        "User-agent: rastro\nUser-agent: otro\nDisallow: /a\nAllow: /a/b\n\n"
        "User-agent: *\nDisallow: /\n"
    )
    assert robots.allowed(text, "Rastro", "https://h.test/a/c") is False
    assert robots.allowed(text, "Rastro", "https://h.test/a/b/c") is True
    assert robots.allowed(text, "Rastro", "https://h.test/z") is True
    assert robots.allowed(text, "Zeta", "https://h.test/z") is False
    assert robots.allowed(text, "Zeta", "https://h.test/robots.txt") is True
