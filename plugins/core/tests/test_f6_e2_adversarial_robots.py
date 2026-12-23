"""Pruebas adversariales de F6-07: robots.txt, redirecciones y esquemas.

Escritas contra REQUIREMENTS.md (F6-01, F6-02, F6-07) y el contrato, sin ver la implementación.
"""

from __future__ import annotations

import time
from typing import Any

import httpx
import pytest
import respx
from core_tests_helpers import spec
from f6_e2_helpers import (
    CONTACTS,
    PAGE,
    flat,
    html,
    invoke,
    site,
    warned,
)

# ---------- contrato ----------


def test_active_y_datos_personales() -> None:
    """F6-07/F6-01: los dos son activos; solo contactos pide base jurídica."""
    assert spec(PAGE).active is True and spec(PAGE).personal_data is False
    assert spec(CONTACTS).active is True and spec(CONTACTS).personal_data is True


# ---------- robots.txt ----------


@respx.mock
async def test_robots_prohibe_a_todos() -> None:
    """`User-agent: *` + `Disallow: /` da error que lo dice y no pide la página."""
    _, pg = site(html("hola"), robots="User-agent: *\nDisallow: /\n")
    for tid in (PAGE, CONTACTS):
        out, _, exc = await invoke(tid, "rastro.URL", "https://example.com/")
        assert exc is not None and "robots" in str(exc).lower() and not out
    assert not pg.called


@respx.mock
async def test_robots_solo_prohibe_a_rastro() -> None:
    """Un grupo propio `Rastro` que prohíbe manda aunque `*` lo permita."""
    _, pg = site(
        html("hola"), robots="User-agent: Rastro\nDisallow: /\n\nUser-agent: *\nAllow: /\n"
    )
    _, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is not None and "robots" in str(exc).lower()
    assert not pg.called


@respx.mock
async def test_robots_prohibe_a_otro_agente_no_a_nosotros() -> None:
    """Un `Disallow: /` para otro bot no nos afecta."""
    site(html("hola"), robots="User-agent: GoogleBot\nDisallow: /\n")
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None and out


@respx.mock
@pytest.mark.parametrize(
    "robots",
    [
        "User-agent: *\nDisallow: /\nAllow: /\n",
        "User-agent: *\nAllow: /\nDisallow: /\n",
        "User-agent: *\nDisallow: /\nAllow: /$\n",
    ],
)
async def test_allow_mas_especifico_gana_a_disallow(robots: str) -> None:
    """RFC 9309: gana la regla más larga; `Allow: /` (misma longitud) gana al empate."""
    site(html("hola"), robots=robots)
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None and out


@respx.mock
async def test_disallow_parcial_no_bloquea_la_raiz() -> None:
    """`Disallow: /privado` no prohíbe `/`."""
    site(html("hola"), robots="User-agent: *\nDisallow: /privado\n")
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None and out


@respx.mock
async def test_disallow_vacio_permite_todo() -> None:
    site(html("hola"), robots="User-agent: *\nDisallow:\n")
    _, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None


@respx.mock
async def test_allow_gana_a_disallow_en_subruta() -> None:
    """`Disallow: /a` + `Allow: /a/publico` permite `/a/publico/x`."""
    respx.route(host="example.com", path="/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /a\nAllow: /a/publico\n")
    )
    respx.route(host="example.com", path="/a/publico/x").mock(
        return_value=httpx.Response(200, html=html("ok"))
    )
    respx.route().mock(return_value=httpx.Response(404))
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/a/publico/x")
    assert exc is None and out
    _, _, exc2 = await invoke(PAGE, "rastro.URL", "https://example.com/a/otra")
    assert exc2 is not None and "robots" in str(exc2).lower()


@respx.mock
@pytest.mark.parametrize("status", [404, 403, 410, 401])
async def test_robots_4xx_cuenta_como_permitido(status: int) -> None:
    respx.route(host="example.com", path="/robots.txt").mock(return_value=httpx.Response(status))
    respx.route(host="example.com", path="/").mock(
        return_value=httpx.Response(200, html=html("ok"))
    )
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None and out


@respx.mock
@pytest.mark.parametrize(
    "robots_resp",
    [
        httpx.Response(500),
        httpx.Response(503, text="User-agent: *\nDisallow: /\n"),
        httpx.ConnectTimeout("lento"),
        httpx.ConnectError("caído"),
    ],
)
async def test_robots_con_fallo_permite_con_aviso(robots_resp: Any) -> None:
    """Un fallo al leer robots.txt cuenta como permitido, con un aviso."""
    respx.route(host="example.com", path="/robots.txt").mock(
        side_effect=robots_resp if isinstance(robots_resp, Exception) else None,
        return_value=robots_resp if not isinstance(robots_resp, Exception) else None,
    )
    respx.route(host="example.com", path="/").mock(
        return_value=httpx.Response(200, html=html("ok"))
    )
    out, ctx, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None and out
    assert warned(ctx)


@respx.mock
async def test_niveles_de_registro_son_los_del_contrato() -> None:
    """Los niveles que se registran son los de `LogLevel` (debug, info, warning, error)."""
    respx.route(host="example.com", path="/robots.txt").mock(return_value=httpx.Response(500))
    respx.route(host="example.com", path="/").mock(
        return_value=httpx.Response(200, html=html("ok"))
    )
    _, ctx, _ = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert ctx.logs and {lvl for lvl, _ in ctx.logs} <= {"debug", "info", "warning", "error"}


@respx.mock
@pytest.mark.parametrize(
    "garbage",
    [
        b"\x00\x01\x02\xff\xfe" * 5000,
        b"\xff\xfe<<<>>>:::\n\r\r\n" * 5000,
        ("Disallow: /zzz\n" * 400_000).encode(),
        b"User-agent:\nDisallow\nAllow:::\n:::\n" * 1000,
        "User-agent: *\nDisallow: /ñ‮\n".encode("utf-16"),
    ],
)
async def test_robots_basura_no_rompe_ni_bloquea(garbage: bytes) -> None:
    """Un robots.txt binario, enorme o malformado no rompe el transform ni prohíbe la raíz."""
    # Referencia de la misma ejecución (también calienta): la misma página con un robots.txt normal.
    site(html("ok"), robots=b"User-agent: *\nDisallow: /privado\n")
    t0 = time.perf_counter()
    await invoke(PAGE, "rastro.URL", "https://example.com/")
    ref = time.perf_counter() - t0
    site(html("ok"), robots=garbage)
    t0 = time.perf_counter()
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert time.perf_counter() - t0 < 20 * ref + 0.5
    assert exc is None and out


@respx.mock
async def test_robots_enorme_se_limita() -> None:
    """Un robots.txt de decenas de MiB no se lee entero (límite de memoria)."""
    big = b"User-agent: *\n" + b"Disallow: /zzz\n" * 3_000_000 + b"Disallow: /\n"
    # Referencia de la misma ejecución (también calienta): la misma página con un robots.txt normal.
    site(html("ok"), robots=b"User-agent: *\nDisallow: /privado\n")
    t0 = time.perf_counter()
    await invoke(PAGE, "rastro.URL", "https://example.com/")
    ref = time.perf_counter() - t0
    site(html("ok"), robots=big)
    t0 = time.perf_counter()
    await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert time.perf_counter() - t0 < 20 * ref + 0.5


@respx.mock
async def test_redireccion_a_otro_host_consulta_su_robots() -> None:
    """Tras una redirección se consulta el robots.txt del host final y, si prohíbe, error."""
    respx.route(host="example.com", path="/robots.txt").mock(return_value=httpx.Response(404))
    respx.route(host="example.com", path="/").mock(
        return_value=httpx.Response(302, headers={"location": "https://otro.org/final"})
    )
    respx.route(host="otro.org", path="/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /\n")
    )
    final = respx.route(host="otro.org", path="/final").mock(
        return_value=httpx.Response(200, html=html("<a href='mailto:x@otro.org'>x</a>"))
    )
    respx.route().mock(return_value=httpx.Response(404))
    for tid in (PAGE, CONTACTS):
        out, _, exc = await invoke(tid, "rastro.URL", "https://example.com/")
        assert exc is not None and "robots" in str(exc).lower() and not out
    assert not final.called


@respx.mock
async def test_redireccion_permitida_devuelve_url_final() -> None:
    """Si el host final lo permite, se sigue y la URL final queda registrada."""
    respx.route(host="example.com", path="/robots.txt").mock(return_value=httpx.Response(404))
    respx.route(host="example.com", path="/").mock(
        return_value=httpx.Response(301, headers={"location": "https://www.example.com/home"})
    )
    respx.route(host="www.example.com", path="/robots.txt").mock(return_value=httpx.Response(404))
    respx.route(host="www.example.com", path="/home").mock(
        return_value=httpx.Response(200, html=html("ok"))
    )
    respx.route().mock(return_value=httpx.Response(404))
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None
    assert "https://www.example.com/home" in [v for o in out for v in flat(o.properties)]


@respx.mock
async def test_bucle_de_redirecciones_no_cuelga() -> None:
    # Referencia de la misma ejecución (también calienta): la misma llamada sin bucle.
    site(html("ok"))
    t0 = time.perf_counter()
    await invoke(PAGE, "rastro.URL", "https://example.com/")
    ref = time.perf_counter() - t0
    respx.clear()
    respx.route(host="example.com", path="/robots.txt").mock(return_value=httpx.Response(404))
    respx.route(host="example.com", path="/").mock(
        return_value=httpx.Response(302, headers={"location": "https://example.com/"})
    )
    t0 = time.perf_counter()
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert time.perf_counter() - t0 < 20 * ref + 0.5
    assert exc is not None or out is not None


# ---------- esquemas y valores de entrada ----------


@respx.mock
@pytest.mark.parametrize(
    "bad", ["ftp://example.com/x", "javascript:alert(1)", "file:///etc/passwd", "data:text/html,x"]
)
@pytest.mark.parametrize("tid", [PAGE, CONTACTS])
async def test_esquemas_no_http_se_rechazan_sin_peticion(tid: str, bad: str) -> None:
    """Solo http/https: cualquier otro esquema da error y no sale ninguna petición."""
    respx.route().mock(return_value=httpx.Response(200, html=html("x")))
    out, _, exc = await invoke(tid, "rastro.URL", bad)
    assert exc is not None and not out
    assert respx.calls.call_count == 0


@respx.mock
@pytest.mark.parametrize("host", ["Example.COM", "example.com.", "EXAMPLE.com"])
async def test_website_con_mayusculas_o_punto_final(host: str) -> None:
    """Un Website en mayúsculas o con punto final se pide al host normalizado."""
    site(html("ok"))
    out, _, exc = await invoke(PAGE, "rastro.Website", host)
    assert exc is None and out
    assert {r.request.url.host.rstrip(".") for r in respx.calls} == {"example.com"}


@respx.mock
async def test_url_con_puerto_pide_robots_del_mismo_origen() -> None:
    """El robots.txt se pide al mismo origen (esquema, host y puerto) de la página."""
    respx.route(host="example.com", port=8443, path="/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /\n")
    )
    pg = respx.route(host="example.com", port=8443, path="/").mock(
        return_value=httpx.Response(200, html=html("ok"))
    )
    respx.route().mock(return_value=httpx.Response(404))
    _, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com:8443/")
    assert exc is not None and "robots" in str(exc).lower() and not pg.called
