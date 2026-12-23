"""F6 seguridad (lote b): páginas hostiles en core.web.* y Wayback (F22, F25, F49)."""

from __future__ import annotations

import time
from collections.abc import Callable

import httpx
import respx
from core_tests_helpers import spec
from f6_e2_helpers import PAGE, html, invoke, site
from test_transforms_nvd_wayback import CDX, cdx, execute


def _link_host() -> Callable[[str], str | None]:
    """`link_host` de `_web` tal como lo importa el transform (el cargador no lo registra)."""
    return spec(PAGE).func.__globals__["link_host"]  # type: ignore[no-any-return]


@respx.mock
async def test_f6sec_f22_dangerous_charset_falls_back_to_utf8() -> None:
    # Con `punycode` o `unicode-escape` el cuerpo se decodificaba con ese códec.
    for charset in ("punycode", "idna", "unicode-escape", "utf-7"):
        respx.clear()
        site(html("x", "<title>hola</title>"), ctype=f"text/html; charset={charset}")
        out, _, exc = await invoke(PAGE, "rastro.Website", "example.com")
        assert exc is None, charset
        assert out[0].properties["title"] == "hola", charset


@respx.mock
async def test_f6sec_f22_allowed_charset_still_decoded() -> None:
    body = html("x", "<title>año</title>").encode("latin-1")
    site(body, ctype="text/html; charset=iso-8859-1")
    out, _, exc = await invoke(PAGE, "rastro.Website", "example.com")
    assert exc is None
    assert out[0].properties["title"] == "año"


@respx.mock
async def test_f6sec_f22_unknown_charset_falls_back() -> None:
    site(html("x", "<title>hola</title>"), ctype="text/html; charset=no-existe")
    out, _, exc = await invoke(PAGE, "rastro.Website", "example.com")
    assert exc is None and out[0].properties["title"] == "hola"


def test_f6sec_f25_overlong_hosts_are_skipped_without_encoding() -> None:
    link_host = _link_host()
    label = "".join(chr(0x4E00 + i) for i in range(2000))
    # Referencia de la misma ejecución: las mismas 20 vueltas con un host corto y válido.
    t0 = time.perf_counter()
    for _ in range(20):
        for _ in range(3):
            link_host("https://www.example.com/x")
    ref = time.perf_counter() - t0
    t0 = time.perf_counter()
    for _ in range(20):
        assert link_host(f"https://{label}.example.com/") is None
        assert link_host(f"https://{'a' * 64}.example.com/") is None
        assert link_host(f"https://{'a.' * 130}com/") is None
    assert time.perf_counter() - t0 < 50 * ref + 0.5
    assert link_host("https://www.Ejemplo.com/x") == "www.ejemplo.com"
    assert link_host("https://bücher.example/") == "xn--bcher-kva.example"


@respx.mock
async def test_f6sec_f49_overlong_archived_url_is_skipped_not_fatal() -> None:
    rows = [
        ["https://a.es/ok", "20200101000000", "200", "text/html"],
        ["https://a.es/" + "x" * 3000, "20200101000000", "200", "text/html"],
        ["https://a.es/ok2", "20200101000000", "200", "text/html"],
    ]
    respx.get(CDX).mock(return_value=httpx.Response(200, json=cdx(*rows)))
    out, ctx = await execute("core.wayback.domain_to_urls", "rastro.Domain", "a.es")
    assert [e.value for e in out] == ["https://a.es/ok", "https://a.es/ok2"]
    assert any(level == "warning" for level, _ in ctx.logs)
