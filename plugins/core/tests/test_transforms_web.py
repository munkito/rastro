"""core.web.page y core.web.contacts con respuestas grabadas (respx), sin red."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any

import httpx
import pytest
import respx
from core_tests_helpers import spec

from rastro_sdk import InEntity
from rastro_sdk.testing import FakeContext

if TYPE_CHECKING:
    from core_tests_helpers import Run

PAGE_ID = "core.web.page"
CONTACTS_ID = "core.web.contacts"
SITE = "https://ejemplo.com"
HTML = {"content-type": "text/html; charset=utf-8"}


def mock_page(body: str | bytes, headers: dict[str, str] | None = None, status: int = 200) -> Any:
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    return respx.get(f"{SITE}/").mock(
        return_value=httpx.Response(status, content=body, headers=headers or HTML)
    )


def by_type(out: list[tuple[str, str, str]], type_id: str) -> list[str]:
    return [v for t, v, _ in out if t == type_id]


@respx.mock
async def test_robots_permite_y_pide_antes_que_la_pagina(run: Run) -> None:
    robots = respx.get(f"{SITE}/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /privado\n")
    )
    pg = respx.get(f"{SITE}/").mock(
        return_value=httpx.Response(200, text="<title>Hola</title>", headers=HTML)
    )
    out, ctx = await run(PAGE_ID, "rastro.URL", f"{SITE}/")
    assert robots.called and pg.called
    assert respx.calls[0].request.url.path == "/robots.txt"
    assert (out[0][0], out[0][1]) == ("rastro.URL", f"{SITE}/")
    assert len(ctx.raws) >= 2


@respx.mock
@pytest.mark.parametrize("agent", ["*", "Rastro"])
async def test_robots_prohibe(run: Run, agent: str) -> None:
    respx.get(f"{SITE}/robots.txt").mock(
        return_value=httpx.Response(200, text=f"User-agent: {agent}\nDisallow: /\n")
    )
    pg = respx.get(f"{SITE}/").mock(return_value=httpx.Response(200, text="x"))
    with pytest.raises(Exception, match=r"robots\.txt"):
        await run(PAGE_ID, "rastro.URL", f"{SITE}/")
    assert not pg.called


@respx.mock
async def test_robots_prohibe_tambien_a_contactos(run: Run) -> None:
    respx.get(f"{SITE}/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /\n")
    )
    with pytest.raises(Exception, match=r"robots\.txt"):
        await run(CONTACTS_ID, "rastro.Website", "ejemplo.com")


@respx.mock
async def test_robots_solo_otro_agente_no_bloquea(run: Run) -> None:
    respx.get(f"{SITE}/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: Otro\nDisallow: /\n")
    )
    respx.get(f"{SITE}/").mock(return_value=httpx.Response(200, text="x", headers=HTML))
    out, _ = await run(PAGE_ID, "rastro.URL", f"{SITE}/")
    assert out


@respx.mock
async def test_robots_404_permite(run: Run) -> None:
    mock_page("<title>Ok</title>")
    out, ctx = await run(PAGE_ID, "rastro.URL", f"{SITE}/")
    assert out and not [m for lvl, m in ctx.logs if lvl == "warning"]


@respx.mock
async def test_robots_error_permite_con_aviso(run: Run) -> None:
    respx.get(f"{SITE}/robots.txt").mock(side_effect=httpx.ConnectError("caído"))
    respx.get(f"{SITE}/").mock(return_value=httpx.Response(200, text="x", headers=HTML))
    out, ctx = await run(PAGE_ID, "rastro.URL", f"{SITE}/")
    assert out
    assert any(lvl == "warning" and "robots.txt" in m for lvl, m in ctx.logs)


@respx.mock
async def test_robots_500_permite_con_aviso(run: Run) -> None:
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(503))
    respx.get(f"{SITE}/").mock(return_value=httpx.Response(200, text="x", headers=HTML))
    out, ctx = await run(PAGE_ID, "rastro.URL", f"{SITE}/")
    assert out and any(lvl == "warning" for lvl, _ in ctx.logs)


@respx.mock
async def test_trunca_a_2_mib(run: Run) -> None:
    filler = "a" * (2 * 1024 * 1024)
    mock_page(filler + '<a href="https://tarde.example/">x</a>' + "<title>Tarde</title>")
    out, ctx = await run(PAGE_ID, "rastro.URL", f"{SITE}/")
    assert by_type(out, "rastro.Domain") == []
    assert any("2 MiB" in m for _, m in ctx.logs)
    assert len(ctx.raws[-1][0]) == 64  # procedencia del cuerpo recortado


@respx.mock
async def test_demasiado_grande_es_error_de_fuente(run: Run) -> None:
    class ResponseTooLarge(Exception):
        pass

    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{SITE}/").mock(side_effect=ResponseTooLarge("x"))
    with pytest.raises(Exception, match="demasiado grande"):
        await run(PAGE_ID, "rastro.URL", f"{SITE}/")


@respx.mock
async def test_redireccion_final_url() -> None:
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{SITE}/").mock(
        return_value=httpx.Response(301, headers={"location": "https://www.ejemplo.com/inicio"})
    )
    respx.get("https://www.ejemplo.com/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://www.ejemplo.com/inicio").mock(
        return_value=httpx.Response(200, text="<title>Inicio</title>", headers=HTML)
    )
    s = spec(PAGE_ID)
    async with httpx.AsyncClient(follow_redirects=True) as http:
        ctx = FakeContext(settings={}, http=http)
        out = await s.func(InEntity("rastro.URL", f"{SITE}/", {}, "e1"), ctx)
    assert out[0].properties["final_url"] == "https://www.ejemplo.com/inicio"
    assert out[0].properties["title"] == "Inicio"
    assert out[0].value == f"{SITE}/"  # mismo valor: se fusiona con la entidad de entrada


async def props_of(value: str = f"{SITE}/", type_id: str = "rastro.URL") -> dict[str, Any]:
    s = spec(PAGE_ID)
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(settings={}, http=http)
        out = await s.func(InEntity(type_id, value, {}, "e1"), ctx)
    return dict(out[0].properties)


@respx.mock
async def test_titulo_normalizado() -> None:
    mock_page("<html><head><title>\n  Ejemplo &amp;   Co &eacute;\n\t</title></head></html>")
    assert (await props_of())["title"] == "Ejemplo & Co é"


@respx.mock
async def test_cabeceras_y_generator() -> None:
    mock_page(
        '<meta name="Generator" content="WordPress 6.4"><title>x</title>',
        {**HTML, "Server": "nginx/1.25", "X-Powered-By": "PHP/8.3"},
    )
    p = await props_of()
    assert p["status_code"] == 200
    assert p["server"] == "nginx/1.25"
    assert p["powered_by"] == "PHP/8.3"
    assert p["generator"] == "WordPress 6.4"
    assert p["content_type"].startswith("text/html")
    assert p["final_url"] == f"{SITE}/"


@respx.mock
async def test_favicon_por_link_y_por_defecto() -> None:
    icon = b"\x00\x01icono"
    mock_page('<link rel="shortcut icon" href="/img/i.png"><title>x</title>')
    respx.get(f"{SITE}/img/i.png").mock(return_value=httpx.Response(200, content=icon))
    assert (await props_of())["favicon_sha256"] == hashlib.sha256(icon).hexdigest()
    respx.clear()
    mock_page("<title>x</title>")
    respx.get(f"{SITE}/favicon.ico").mock(return_value=httpx.Response(200, content=icon))
    assert (await props_of())["favicon_sha256"] == hashlib.sha256(icon).hexdigest()


@respx.mock
async def test_favicon_error_o_grande_se_omite() -> None:
    mock_page('<link rel="icon" href="/a.ico">')
    respx.get(f"{SITE}/a.ico").mock(side_effect=httpx.ConnectError("x"))
    respx.get(f"{SITE}/favicon.ico").mock(
        return_value=httpx.Response(200, content=b"0" * (256 * 1024 + 1))
    )
    assert "favicon_sha256" not in await props_of()


@respx.mock
async def test_enlaces_solo_externos_sin_duplicar(run: Run) -> None:
    mock_page(
        '<a href="/interno">a</a><a href="https://www.ejemplo.com/x">www</a>'
        '<a href="https://Otro.Example/a">1</a><a href="https://otro.example/b">2</a>'
        '<a href="//cdn.example/x">3</a><a href="mailto:a@b.example">m</a>'
        '<a href="http://192.0.2.7/">ip</a><a href="javascript:alert(1)">j</a>'
        '<a href="ftp://ftp.example/">f</a><a href="https://sub.ejemplo.com/">s</a>'
    )
    out, _ = await run(PAGE_ID, "rastro.URL", f"{SITE}/")
    assert by_type(out, "rastro.Domain") == ["otro.example", "cdn.example", "sub.ejemplo.com"]
    assert {lbl for t, _, lbl in out if t == "rastro.Domain"} == {"enlaza a"}


@respx.mock
async def test_limite_de_dominios(run: Run) -> None:
    mock_page("".join(f'<a href="https://s{i}.example/">x</a>' for i in range(20)))
    out, ctx = await run(PAGE_ID, "rastro.URL", f"{SITE}/", limit=3)
    assert len(by_type(out, "rastro.Domain")) == 3
    assert any("20" in m for _, m in ctx.logs)


@respx.mock
async def test_entrada_website_usa_https_host(run: Run) -> None:
    pg = mock_page("<title>Sitio</title>")
    out, _ = await run(PAGE_ID, "rastro.Website", "ejemplo.com")
    assert pg.called
    assert out[0][:2] == ("rastro.Website", "ejemplo.com")


@pytest.mark.parametrize(
    "value", ["ftp://ejemplo.com/", "javascript:alert(1)", "file:///etc/passwd"]
)
async def test_entrada_no_http_se_rechaza(run: Run, value: str) -> None:
    with pytest.raises(Exception, match="http"):
        await run(PAGE_ID, "rastro.URL", value)
    with pytest.raises(Exception, match="http"):
        await run(CONTACTS_ID, "rastro.URL", value)


async def test_url_sin_esquema_se_rechaza(run: Run) -> None:
    with pytest.raises(Exception, match="http"):
        await run(PAGE_ID, "rastro.URL", "ejemplo.com")


@respx.mock
async def test_html_hostil_no_rompe(run: Run) -> None:
    huge = "x" * 500_000
    mock_page(
        f'<title>Ok</title><div><a href="{huge}">a<a href="https://ok.example/"><b><i>'
        '<script>var m="oculto@script.example";</script><p attr="'
    )
    out, _ = await run(PAGE_ID, "rastro.URL", f"{SITE}/")
    assert out[0][0] == "rastro.URL"
    assert "ok.example" in by_type(out, "rastro.Domain")


@respx.mock
async def test_titulo_sin_cerrar_no_rompe(run: Run) -> None:
    mock_page("<title>Roto <a href='https://ok.example/'>" + "y" * 10_000)
    out, _ = await run(PAGE_ID, "rastro.URL", f"{SITE}/")
    assert out[0][0] == "rastro.URL"
    assert len((await props_of()).get("title", "")) <= 300


@respx.mock
async def test_pagina_no_html_no_se_analiza() -> None:
    mock_page(b"%PDF-1.4 <title>no</title>", {"content-type": "application/pdf"})
    p = await props_of()
    assert "title" not in p and p["status_code"] == 200


@respx.mock
async def test_error_http_solo_estado(run: Run) -> None:
    mock_page('<title>404</title><a href="https://x.example/">x</a>', status=404)
    out, _ = await run(PAGE_ID, "rastro.URL", f"{SITE}/")
    assert len(out) == 1
    assert (await props_of())["status_code"] == 404


@respx.mock
async def test_conexion_fallida_es_error_de_fuente(run: Run) -> None:
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{SITE}/").mock(side_effect=httpx.ConnectError("x"))
    with pytest.raises(Exception, match="no se pudo contactar"):
        await run(PAGE_ID, "rastro.URL", f"{SITE}/")


def test_declaracion_de_los_transforms() -> None:
    for tid, personal in ((PAGE_ID, False), (CONTACTS_ID, True)):
        s = spec(tid)
        assert s.personal_data is personal
        assert s.rate_limit == "1/s"
        assert s.cache_ttl == 86400
        assert set(s.inputs) == {"rastro.URL", "rastro.Website"}


# ---------------------------------------------------------------- contactos


@respx.mock
async def test_contactos_mailto_tel_y_texto(run: Run) -> None:
    mock_page(
        '<a href="mailto:Info@Ejemplo.com?subject=Hola">c</a>'
        '<a href="mailto:a@x.example,b@x.example">m</a>'
        '<a href="tel:+34 600 123-456">t</a><a href="tel:+34600123456">t2</a>'
        '<a href="tel:123">corto</a>'
        "<p>Escribe a ventas@ejemplo.com o a info@ejemplo.com. Tel 91 123 45 67</p>"
        "<img alt='logo@2x.png'><p>logo@2x.png</p>"
    )
    out, _ = await run(CONTACTS_ID, "rastro.URL", f"{SITE}/")
    assert by_type(out, "rastro.EmailAddress") == [
        "info@ejemplo.com",
        "a@x.example",
        "b@x.example",
        "ventas@ejemplo.com",
    ]
    assert by_type(out, "rastro.PhoneNumber") == ["+34600123456"]
    assert {lbl for _, _, lbl in out} == {"publicado en"}


@respx.mock
async def test_contactos_ignora_scripts_estilos_y_comentarios(run: Run) -> None:
    mock_page(
        "<script>var e='script@ejemplo.com'</script><style>a{b:'css@ejemplo.com'}</style>"
        "<!-- comentario@ejemplo.com --><noscript>ns@ejemplo.com</noscript><p>real@ejemplo.com</p>"
    )
    out, _ = await run(CONTACTS_ID, "rastro.Website", "ejemplo.com")
    assert by_type(out, "rastro.EmailAddress") == ["real@ejemplo.com"]


@respx.mock
async def test_contactos_limite_y_ruido(run: Run) -> None:
    mock_page("".join(f"<p>u{i}@ejemplo.com</p>" for i in range(30)) + "@@@ a@ @b.c " + "a" * 9000)
    out, ctx = await run(CONTACTS_ID, "rastro.URL", f"{SITE}/", limit=5)
    assert len(out) == 5
    assert any("30" in m for _, m in ctx.logs)


@respx.mock
async def test_contactos_registra_procedencia(run: Run) -> None:
    mock_page("<p>a@ejemplo.com</p>")
    _, ctx = await run(CONTACTS_ID, "rastro.URL", f"{SITE}/")
    assert ctx.raws[-1][1] == f"{SITE}/"
