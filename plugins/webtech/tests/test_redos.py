"""ReDoS: las expresiones de las huellas son de un tercero (F6b2-03).

Los umbrales de tiempo son relativos a una referencia medida en la misma prueba, nunca absolutos.
"""

import time
from collections.abc import Callable
from typing import Any

import httpx
import respx
from webtech_tests_helpers import SITE, module, run_wapp, transform_globals

MATCH = module("transforms", "_match")
PATTERNS = module("transforms", "_patterns")
FETCH = module("transforms", "_fetch")

# Catastróficas con un motor que retrocede (`re` de Python): exponenciales o casi
HOSTILE = ["(a+)+$", "(a|a)*b", "(x+x+)+y", "(a|aa)+$", "^(a?){25}a{25}$", "(\\w+\\s?)+$"]


def _page(html: str) -> Any:
    return FETCH.Page(f"{SITE}/", 200, {"server": "a" * 8192}, {}, html, {}, [])


def _fps(patterns: list[str], copies: int = 20) -> list[dict[str, Any]]:
    return [
        {"n": f"T{i}-{j}", "t": [p], "h": {"server": p}}
        for i, p in enumerate(patterns)
        for j in range(copies)
    ]


def _timed(fn: Callable[[], Any]) -> float:
    best = float("inf")
    for _ in range(3):
        start = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - start)
    return best


def _clear() -> None:
    PATTERNS.compile_pattern.cache_clear()


def test_hostile_patterns_cost_about_the_same_as_a_full_linear_scan() -> None:
    html = "a" * (256 * 1024) + "!"
    # referencia: expresiones benignas que también tienen que recorrer todo el texto
    reference = _fps(["a[^a]b", "a!x", "b+c", "q(r|s)t", "aaaaz", "a{3}!b"])
    hostile = _fps(HOSTILE)
    page = _page(html)
    _clear()
    t_ref = _timed(lambda: MATCH.detect(reference, page))
    _clear()
    t_bad = _timed(lambda: MATCH.detect(hostile, page))
    assert t_bad < 25 * t_ref, (t_bad, t_ref)  # medido: ~1 vez la referencia


def test_cost_grows_linearly_with_the_input() -> None:
    hostile = _fps(HOSTILE, copies=5)
    small, big = _page("a" * (32 * 1024) + "!"), _page("a" * (256 * 1024) + "!")
    _clear()
    MATCH.detect(hostile, small)  # compila fuera de la medida
    t_small = _timed(lambda: MATCH.detect(hostile, small))
    t_big = _timed(lambda: MATCH.detect(hostile, big))
    # 8 veces más texto: lineal da ~8; exponencial no acabaría
    assert t_big < 8 * 4 * t_small, (t_big, t_small)


def test_patterns_run_on_re2_not_on_python_re() -> None:
    compiled = PATTERNS.compile_pattern("(a+)+$")
    assert type(compiled.regex).__module__.startswith("re2")
    for bad in ["(a)\\1", "(?=a)b", "(?<!a)b", "a{1001}", "x" * 1001, "[z-a]", "a\x00"]:
        assert PATTERNS.compile_pattern(bad) is None, bad
    assert PATTERNS.match("(a)\\1", "aa") is None


def test_deadline_stops_and_reports_partial_results() -> None:
    ticks = iter(range(10_000))
    fps = [{"n": f"T{i}", "t": ["marca"]} for i in range(100)]
    result = MATCH.detect(fps, _page("marca"), deadline=10, clock=lambda: float(next(ticks)))
    assert result.timed_out is True
    assert 0 < len(result.found) < 100


@respx.mock
async def test_transform_warns_when_the_deadline_runs_out(monkeypatch: Any) -> None:
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{SITE}/").mock(return_value=httpx.Response(200, text="<p>x</p>"))
    match_globals = transform_globals("_match")
    monkeypatch.setitem(match_globals, "DEADLINE_SECONDS", -1.0)
    _, ctx = await run_wapp()
    assert any("plazo" in m for level, m in ctx.logs if level == "warning")


def test_version_template_is_bounded() -> None:
    assert PATTERNS.resolve_version("\\1", ("1.2.3",)) == "1.2.3"
    assert PATTERNS.resolve_version("\\1?yes:no", ("",)) == "no"
    assert PATTERNS.resolve_version("\\1?yes:no", ("x",)) == "yes"
    assert PATTERNS.resolve_version("\\1", ("9" * 65,)) == ""  # demasiado larga
    assert PATTERNS.resolve_version("\\1", ("<script>",)) == ""  # caracteres raros
    assert PATTERNS.resolve_version("\\7", ("1",)) == ""  # grupo que no existe
    assert PATTERNS.resolve_version("\\1", (None,)) == ""


@respx.mock
async def test_page_is_read_up_to_256_kib() -> None:
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{SITE}/").mock(return_value=httpx.Response(200, text="b" * 3_000_000))
    async with httpx.AsyncClient() as http:
        from rastro_sdk import InEntity
        from rastro_sdk.testing import FakeContext

        ctx = FakeContext(http=http)
        page = await FETCH.fetch_page(InEntity("rastro.Website", "ejemplo.example", {}, "e"), ctx)
    assert len(page.html) == 256 * 1024
    assert ctx.raws  # se registra lo leído


@respx.mock
async def test_ftp_redirect_is_refused() -> None:
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{SITE}/").mock(
        return_value=httpx.Response(302, headers={"location": "ftp://ejemplo.example/x"})
    )
    try:
        await run_wapp()
    except Exception as exc:
        assert "no es http" in str(exc) or "InvalidURL" in str(exc)
    else:
        raise AssertionError("debía fallar")
    assert respx.calls.call_count == 2
