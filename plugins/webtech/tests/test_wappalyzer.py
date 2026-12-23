"""`webtech.wappalyzer.website` con respuestas grabadas (respx): detección, robots y límites."""

import httpx
import pytest
import respx
from webtech_tests_helpers import SITE, by_name, loaded_ctx, run_wapp

from rastro_sdk.datasets import DatasetNotReady
from rastro_sdk.testing import FakeContext

PAGE = """<!doctype html><html><head>
<meta name="generator" content="AcmeCMS 4.2.1">
<meta name="backref-ok" content="1">
<script src="/static/angularlike.min.js?v=1.8.3"></script>
</head><body><div class="acme-shop">tienda</div><p>acme-orphan-addon</p></body></html>"""
HEADERS = {
    "content-type": "text/html; charset=utf-8",
    "server": "ProdServer/2.4",
    "x-powered-by": "PhpLike/8.1",
    "x-acme-cache": "HIT",
    "x-ternary": "beta",
}


def _site(router: respx.MockRouter, *, robots: str = "", html: str = PAGE, **kw: object) -> None:
    router.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(200, text=robots))
    headers = [*HEADERS.items(), ("set-cookie", "acme_session=abc; Path=/")]
    headers.append(("set-cookie", "_glob_xyz=1"))
    router.get(f"{SITE}/").mock(
        return_value=httpx.Response(kw.get("status", 200), headers=headers, text=html)  # type: ignore[arg-type]
    )


@respx.mock
async def test_detects_by_every_field_with_versions_and_categories() -> None:
    _site(respx.mock)
    out, ctx = await run_wapp()
    found = by_name(out)
    assert {"AcmeCMS", "AcmeShop", "AngularLike", "BackrefTech", "TernaryTech"} <= set(found)
    assert {"ProdServer", "PhpLike", "SqlLike", "CookieGlob"} <= set(found)
    acme = found["AcmeCMS"]
    assert acme.type_id == "rastro.Technology" and acme.value == "AcmeCMS 4.2.1"
    assert acme.properties == {
        "name": "AcmeCMS",
        "version": "4.2.1",
        "confidence": 100,
        "categories": ["CMS"],
        "website": "https://acmecms.example",
    }
    assert acme.link_label == "usa"
    assert found["ProdServer"].properties["version"] == "2.4"
    assert "website" not in found["ProdServer"].properties  # javascript: descartado
    assert found["AngularLike"].properties["version"] == "1.8.3"
    assert found["TernaryTech"].properties["version"] == "beta"
    assert found["PhpLike"].properties["categories"] == ["Programming languages"]
    assert ctx.raws and ctx.raws[-1][1] == f"{SITE}/"


@respx.mock
async def test_requires_drops_technologies_whose_requirement_is_missing() -> None:
    _site(respx.mock)
    out, _ = await run_wapp()
    assert "AcmeOrphanAddon" not in by_name(out)


@respx.mock
async def test_implies_adds_with_the_lowest_confidence() -> None:
    html = '<meta name="generator" content="AcmeCMS">'
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{SITE}/").mock(return_value=httpx.Response(200, text=html))
    out, _ = await run_wapp()
    found = by_name(out)
    assert set(found) == {"AcmeCMS", "PhpLike", "SqlLike"}
    assert found["PhpLike"].properties["confidence"] == 100
    assert found["SqlLike"].properties["confidence"] == 50  # etiqueta de AcmeCMS
    assert found["AcmeCMS"].value == "AcmeCMS"  # sin versión


@respx.mock
async def test_confidence_tags_add_up_to_a_partial_score() -> None:
    respx.get("https://app.example/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://app.example/app/").mock(return_value=httpx.Response(200, text="<p>x</p>"))
    out, _ = await run_wapp("https://app.example/app/", "rastro.URL")
    assert by_name(out)["AngularLike"].properties["confidence"] == 40  # solo la URL


@respx.mock
async def test_dataset_not_downloaded_means_no_request_to_the_site() -> None:
    route = respx.get(f"{SITE}/")
    ctx = FakeContext(limit=50)
    ctx.datasets.allowed = {"webtech.fingerprints", "webtech.fingerprints_rz"}
    with pytest.raises(DatasetNotReady):
        await run_wapp(ctx=ctx)
    assert not route.called


@respx.mock
async def test_second_dataset_missing_still_works_with_a_warning() -> None:
    _site(respx.mock)
    out, ctx = await run_wapp(second=False)
    found = by_name(out)
    assert "AcmeCMS" in found and "PhpLike" not in found
    assert any("r a z" in m for _, m in ctx.logs)


@respx.mock
async def test_robots_txt_forbids_the_page() -> None:
    _site(respx.mock, robots="User-agent: *\nDisallow: /\n")
    with pytest.raises(Exception, match=r"robots\.txt"):
        await run_wapp()
    assert not respx.routes[1].called


@respx.mock
async def test_follows_redirects_checking_robots_on_each_host() -> None:
    respx.get("https://ejemplo.example/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://ejemplo.example/").mock(
        return_value=httpx.Response(301, headers={"location": "https://www.ejemplo.example/es/"})
    )
    respx.get("https://www.ejemplo.example/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /es/\n")
    )
    with pytest.raises(Exception, match=r"robots\.txt"):
        await run_wapp()


@respx.mock
async def test_redirect_loop_is_an_error() -> None:
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{SITE}/").mock(return_value=httpx.Response(302, headers={"location": "/"}))
    with pytest.raises(Exception, match="demasiadas redirecciones"):
        await run_wapp()


@respx.mock
async def test_non_http_redirect_is_an_error() -> None:
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{SITE}/").mock(
        return_value=httpx.Response(302, headers={"location": "javascript:alert(1)"})
    )
    # httpx ya rechaza la redirección al construir el siguiente salto (InvalidURL); si no, la
    # comprobación propia la para: en los dos casos, error sin más peticiones
    with pytest.raises(Exception, match=r"no es http|InvalidURL"):
        await run_wapp()
    assert respx.calls.call_count == 2


@pytest.mark.parametrize("value", ["ftp://x.example/", "", "a/b", "file:///etc/passwd"])
async def test_rejects_non_http_inputs(value: str) -> None:
    with pytest.raises(Exception, match="http"):
        await run_wapp(value, "rastro.URL" if "://" in value else "rastro.Website")


@respx.mock
async def test_binary_content_is_not_parsed_but_headers_count() -> None:
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{SITE}/").mock(
        return_value=httpx.Response(
            200,
            headers={"content-type": "image/png", "server": "ProdServer"},
            content=b"\x89PNG acme-shop AcmeCMS",
        )
    )
    out, _ = await run_wapp()
    assert set(by_name(out)) == {"ProdServer"}


@respx.mock
async def test_error_page_is_still_compared() -> None:
    _site(respx.mock, status=503)
    out, ctx = await run_wapp()
    assert "AcmeCMS" in by_name(out)
    assert any("503" in m for _, m in ctx.logs)


@respx.mock
async def test_network_error_is_a_clean_message() -> None:
    respx.get(f"{SITE}/robots.txt").mock(side_effect=httpx.ConnectError("boom"))
    respx.get(f"{SITE}/").mock(side_effect=httpx.ConnectError("boom"))
    with pytest.raises(Exception, match=r"no se pudo contactar con ejemplo\.example"):
        await run_wapp()


@respx.mock
async def test_results_are_capped_by_limit() -> None:
    _site(respx.mock)
    async with httpx.AsyncClient() as http:
        ctx = loaded_ctx(http, limit=3)
        out, ctx = await run_wapp(ctx=ctx)
    assert len(out) == 3
    assert [e.properties["confidence"] for e in out] == sorted(
        (e.properties["confidence"] for e in out), reverse=True
    )


@respx.mock
async def test_hostile_page_values_are_capped() -> None:
    huge_header = "x" * 100_000
    headers = [(f"x-relleno-{i}", huge_header) for i in range(300)]
    headers += [("set-cookie", f"c{i}=" + "v" * 50_000) for i in range(200)]
    metas = "".join(f'<meta name="m{i}" content="{"y" * 20_000}">' for i in range(50))
    scripts = "".join(f'<script src="/s{i}.js"></script>' for i in range(1000))
    respx.get(f"{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{SITE}/").mock(
        return_value=httpx.Response(200, headers=headers, text=metas + scripts + "z" * 2_000_000)
    )
    out, ctx = await run_wapp()
    assert out == [] or all(e.type_id == "rastro.Technology" for e in out)
    fetch_page = __import__("webtech_tests_helpers").transform_globals("_fetch")
    assert fetch_page["MAX_HTML_BYTES"] == 256 * 1024
    assert any("256 KiB" in m for _, m in ctx.logs)
