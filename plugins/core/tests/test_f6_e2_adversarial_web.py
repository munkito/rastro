"""Pruebas adversariales de F6-07: `core.web.page`, límite de 2 MiB y rendimiento.

Escritas contra REQUIREMENTS.md (F6-01, F6-02, F6-07) y el contrato, sin ver la implementación.
"""

from __future__ import annotations

import hashlib
import time

import httpx
import pytest
import respx
from f6_e2_helpers import (
    CONTACTS,
    MIB,
    PAGE,
    flat,
    html,
    invoke,
    site,
    truncation_noted,
    values_of,
)

# ---------- límite de 2 MiB ----------


@respx.mock
async def test_page_no_lee_mas_alla_de_2_mib() -> None:
    """Un título y un enlace tras los 2 MiB no cuentan, y se avisa al recortar."""
    body = (
        "<html><head><title>Primero</title></head><body>"
        + "x" * (2 * MIB)
        + "<a href='https://tarde.example/'>t</a></body></html>"
    )
    site(body.encode())
    out, ctx, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None
    assert "tarde.example" not in values_of(out, "rastro.Domain")
    assert truncation_noted(ctx)


@respx.mock
async def test_page_titulo_tras_2_mib_no_aparece() -> None:
    body = "<html><head>" + "<!-- -->" * ((2 * MIB) // 8 + 1) + "<title>TardioXYZ</title></head>"
    assert body.index("TardioXYZ") > 2 * MIB
    site(body.encode())
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None
    assert not any("TardioXYZ" in str(v) for o in out for v in flat(o.properties))


@respx.mock
async def test_contacts_ignora_correo_y_tel_tras_2_mib() -> None:
    pad = "<p>relleno</p>" * ((2 * MIB) // 14 + 1)
    body = f"<html><body><a href='mailto:ok@example.com'>a</a>{pad}"
    body += "<a href='mailto:tarde@example.com'>b</a><a href='tel:+34600111222'>t</a>"
    assert body.index("tarde@") > 2 * MIB
    site(body.encode())
    out, ctx, exc = await invoke(CONTACTS, "rastro.URL", "https://example.com/")
    assert exc is None
    assert values_of(out, "rastro.EmailAddress") == ["ok@example.com"]
    assert values_of(out, "rastro.PhoneNumber") == []
    assert truncation_noted(ctx)


@respx.mock
async def test_contacts_justo_dentro_de_2_mib_si_cuenta() -> None:
    """Un correo al principio de un cuerpo de exactamente 2 MiB sí cuenta, sin aviso de recorte."""
    head = "<html><body><a href='mailto:dentro@example.com'>a</a>"
    body = head + "x" * (2 * MIB - len(head))
    assert len(body) == 2 * MIB
    site(body.encode())
    out, _, exc = await invoke(CONTACTS, "rastro.URL", "https://example.com/")
    assert exc is None and values_of(out, "rastro.EmailAddress") == ["dentro@example.com"]


@respx.mock
@pytest.mark.parametrize(
    "evil",
    [
        "<div>" * 400_000,
        "<a " * 700_000,
        "<!--" * 500_000,
        "<script>" * 260_000,
        "&" * (2 * MIB),
        "<" * (2 * MIB),
        "a." * MIB,
        "a@" * MIB,
        "<p><a href='mailto:" * 100_000,
    ],
)
@pytest.mark.parametrize("tid", [PAGE, CONTACTS])
async def test_html_patologico_de_2_mib_es_rapido(tid: str, evil: str) -> None:
    """HTML patológico de 2 MiB: tarda del orden de 2 MiB de HTML normal y no rompe."""
    # Calentamiento: la primera llamada importa y compila módulos (en un entorno limpio, sin .pyc,
    # eran segundos de `compile` dentro de la medida).
    site(b"<html><body>x</body></html>")
    await invoke(tid, "rastro.URL", "https://example.com/")
    # Referencia de la misma ejecución (sin umbrales absolutos): 2 MiB de párrafos normales.
    site(("<p>texto normal</p>" * (2 * MIB // 19)).encode())
    t0 = time.perf_counter()
    await invoke(tid, "rastro.URL", "https://example.com/")
    ref = time.perf_counter() - t0
    _, page = site(evil.encode()[: 2 * MIB + 5])
    t0 = time.perf_counter()
    out, _, exc = await invoke(tid, "rastro.URL", "https://example.com/")
    elapsed = time.perf_counter() - t0
    assert page.calls.last.response.content.startswith(evil[:16].encode())  # se midió el malo
    assert elapsed < 4 * ref + 1, (elapsed, ref)  # un coste cuadrático serían minutos
    assert exc is None or out == []


# ---------- page ----------


@respx.mock
async def test_page_titulo_con_entidades_y_saltos() -> None:
    site(html("x", "<title>\n  Caf&eacute; &amp;\n  Co &#8364;\n</title>"))
    out, _, _ = await invoke(PAGE, "rastro.URL", "https://example.com/")
    texts = [v for o in out for v in flat(o.properties) if isinstance(v, str) and "Caf" in v]
    assert texts and texts[0].split() == ["Café", "&", "Co", "€"]


@respx.mock
async def test_page_titulo_larguisimo_no_revienta() -> None:
    site(html("x", "<title>" + "T" * 500_000 + "</title>"))
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None
    longest = max(
        (len(v) for o in out for v in flat(o.properties) if isinstance(v, str)), default=0
    )
    assert longest < 500_000


@respx.mock
async def test_page_cabeceras_generador_y_estado() -> None:
    site(
        html("x", '<META NAME="Generator" CONTENT="WordPress 6.4"><title>T</title>'),
        headers={"Server": "nginx/1.25", "X-Powered-By": "PHP/8.3"},
    )
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None
    props = [v for o in out for v in flat(o.properties)]
    for expected in ("nginx/1.25", "PHP/8.3", "WordPress 6.4", "T"):
        assert expected in props
    assert 200 in props or "200" in props


@respx.mock
@pytest.mark.parametrize("status", [404, 500, 503])
async def test_page_con_error_http_no_revienta(status: int) -> None:
    """Un 4xx/5xx no rompe; si devuelve resultado, registra el estado."""
    # Referencia de la misma ejecución (también calienta): la misma página con estado 200.
    site(html("x", "<title>Roto</title>"))
    t0 = time.perf_counter()
    await invoke(PAGE, "rastro.URL", "https://example.com/")
    ref = time.perf_counter() - t0
    site(html("x", "<title>Roto</title>"), status=status)
    t0 = time.perf_counter()
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert time.perf_counter() - t0 < 20 * ref + 0.5
    if exc is None and out:
        props = [v for o in out for v in flat(o.properties)]
        assert status in props or str(status) in props


@respx.mock
@pytest.mark.parametrize("ctype", ["application/pdf", "image/png", "application/json", ""])
@pytest.mark.parametrize("tid", [PAGE, CONTACTS])
async def test_contenido_no_html_no_revienta(tid: str, ctype: str) -> None:
    # Referencia de la misma ejecución (también calienta): una página HTML normal.
    site(html("x", "<title>ok</title>"))
    t0 = time.perf_counter()
    await invoke(tid, "rastro.URL", "https://example.com/")
    ref = time.perf_counter() - t0
    site(b"%PDF-1.4 \x00\xff mailto:x@example.com <a href='https://z.example'>", ctype=ctype)
    t0 = time.perf_counter()
    await invoke(tid, "rastro.URL", "https://example.com/")
    assert time.perf_counter() - t0 < 20 * ref + 0.5


@respx.mock
async def test_page_enlaces_dominios_de_otros_hosts() -> None:
    """Relativos y del mismo host no son dominio; sin repetir aunque cambie caja o ruta."""
    site(
        html(
            "<a href='/rel'>r</a><a href='rel2'>r</a><a href='https://example.com/x'>m</a>"
            "<a href='https://EXAMPLE.com/y'>m</a><a href='//example.com/z'>m</a>"
            "<a href='https://Otro.ORG/a'>1</a><a href='https://otro.org/b'>2</a>"
            "<a href='https://otro.org:8443/c'>3</a><a href='mailto:a@ajeno.org'>m</a>"
            "<a href='javascript:void(0)'>j</a><a href='#ancla'>h</a><a href='tel:123'>t</a>"
            "<a href='https://bücher.example/'>idn</a>"
        )
    )
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None
    doms = values_of(out, "rastro.Domain")
    assert len(doms) == len(set(doms))
    assert "otro.org" in doms and "example.com" not in doms
    assert "ajeno.org" not in doms
    assert not any(d.startswith(("javascript", "rel", "#")) or d == "" for d in doms)
    assert {"xn--bcher-kva.example", "bücher.example"} & set(doms)
    for o in out:
        if o.type_id == "rastro.Domain":
            assert o.link_label == "enlaza a"


@respx.mock
async def test_page_limite_de_dominios() -> None:
    links = "".join(f"<a href='https://h{i}.example.org/'>x</a>" for i in range(60))
    site(html(links))
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/", limit=3)
    assert exc is None and len(values_of(out, "rastro.Domain")) <= 3


@respx.mock
async def test_page_favicon_mismo_host_hash_sha256() -> None:
    ico = bytes(range(256)) * 4
    respx.route(host="example.com", path="/f.ico").mock(
        return_value=httpx.Response(200, content=ico)
    )
    site(html("x", "<link rel='icon' href='/f.ico'>"))
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None
    assert hashlib.sha256(ico).hexdigest() in [v for o in out for v in flat(o.properties)]


@respx.mock
async def test_page_favicon_de_otro_host_no_se_pide() -> None:
    ajeno = respx.route(host="cdn.ajeno.org").mock(return_value=httpx.Response(200, content=b"x"))
    site(html("x", "<link rel='icon' href='https://cdn.ajeno.org/f.ico'>"))
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None and out is not None
    assert not ajeno.called


@respx.mock
async def test_page_favicon_mayor_de_256_kib_se_ignora() -> None:
    ico = b"\x01" * (256 * 1024 + 1)
    respx.route(host="example.com", path="/f.ico").mock(
        return_value=httpx.Response(200, content=ico)
    )
    site(html("x", "<link rel='icon' href='/f.ico'>"))
    out, _, exc = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert exc is None
    assert hashlib.sha256(ico).hexdigest() not in [v for o in out for v in flat(o.properties)]


@respx.mock
async def test_page_favicon_de_exactamente_256_kib_cuenta() -> None:
    ico = b"\x02" * (256 * 1024)
    respx.route(host="example.com", path="/f.ico").mock(
        return_value=httpx.Response(200, content=ico)
    )
    site(html("x", "<link rel='icon' href='/f.ico'>"))
    out, _, _ = await invoke(PAGE, "rastro.URL", "https://example.com/")
    assert hashlib.sha256(ico).hexdigest() in [v for o in out for v in flat(o.properties)]


@respx.mock
async def test_page_enriquece_la_propia_entrada() -> None:
    """F6-02: el resultado con tipo y valor de la entrada es la propia entrada."""
    site(html("x", "<title>T</title>"))
    out, _, _ = await invoke(PAGE, "rastro.URL", "https://example.com/")
    own = [o for o in out if o.type_id == "rastro.URL"]
    assert len(own) == 1 and own[0].value == "https://example.com/"
