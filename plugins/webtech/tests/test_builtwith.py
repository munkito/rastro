"""`webtech.builtwith.domain` con respuestas grabadas (respx): éxito, errores y la clave a salvo."""

import json
import logging
from typing import Any

import httpx
import pytest
import respx
from webtech_tests_helpers import by_name, run_builtwith

from rastro_sdk.errors import QuotaExhausted

URL = "https://api.builtwith.com/v27/api.json"
KEY = "test-key-123"


def _tech(name: Any, **kw: Any) -> dict[str, Any]:
    return {"Name": name, "Tag": "Web Server", "Categories": ["Web Server"], **kw}


def _paths(techs: tuple[Any, ...]) -> list[Any]:
    return [{"Technologies": list(techs)}]


def _body(*techs: Any, paths: list[Any] | None = None) -> dict[str, Any]:
    return {
        "Results": [{"Lookup": "ejemplo.example", "Result": {"Paths": paths or _paths(techs)}}],
        "Errors": [],
    }


def _mock(status: int = 200, body: Any = None, **kw: Any) -> respx.Route:
    content = body if isinstance(body, bytes) else json.dumps(body or _body()).encode()
    return respx.get(URL).mock(return_value=httpx.Response(status, content=content, **kw))


def _no_key_anywhere(out: list[Any], ctx: Any, caplog: pytest.LogCaptureFixture) -> None:
    dumped = json.dumps(
        [(e.type_id, e.value, e.properties, e.link_label) for e in out], ensure_ascii=False
    )
    assert KEY not in dumped
    assert all(KEY not in m for _, m in ctx.logs)
    assert all(KEY not in url for _, url in ctx.raws)
    assert KEY not in caplog.text


@respx.mock
async def test_success_maps_technologies(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    route = _mock(
        body=_body(
            _tech("nginx", confidence=1),
            _tech("Google Analytics", Tag="analytics", Categories=["Audience Measurement"]),
            _tech("NGINX"),  # repetida, otra capitalización
        )
    )
    out, ctx = await run_builtwith()
    found = by_name(out)
    assert set(found) == {"nginx", "Google Analytics"}
    assert found["nginx"].properties == {
        "name": "nginx",
        "categories": ["Web Server"],
        "confidence": 100,
    }
    cats = found["Google Analytics"].properties["categories"]
    assert cats == ["analytics", "Audience Measurement"]
    assert found["nginx"].type_id == "rastro.Technology" and found["nginx"].value == "nginx"
    req = route.calls.last.request
    assert req.headers["authorization"] == f"API {KEY}"
    assert KEY not in str(req.url)  # la clave nunca en la URL
    assert req.url.params["LOOKUP"] == "ejemplo.example" and req.url.params["NOPII"] == "yes"
    assert ctx.raws[0][1].startswith(URL + "?LOOKUP=ejemplo.example")
    _no_key_anywhere(out, ctx, caplog)


@respx.mock
async def test_subdomain_www_and_case_are_normalised() -> None:
    route = _mock()
    await run_builtwith("WWW.Ejemplo.Example.")
    assert route.calls.last.request.url.params["LOOKUP"] == "ejemplo.example"


@pytest.mark.parametrize("value", ["", "no es dominio", "https://x.example/", "a" * 300, "1.2.3.4"])
async def test_invalid_domain_is_rejected_without_request(value: str) -> None:
    with respx.mock(assert_all_called=False) as router:
        route = router.get(URL)
        with pytest.raises(Exception, match="no es un dominio"):
            await run_builtwith(value)
        assert not route.called


async def test_missing_key_is_a_clear_error() -> None:
    with pytest.raises(Exception, match="falta la clave de BuiltWith"):
        await run_builtwith(key=None)


@pytest.mark.parametrize("status", [401, 403])
@respx.mock
async def test_rejected_key_has_own_message(status: int, caplog: pytest.LogCaptureFixture) -> None:
    _mock(status, body=f'{{"error": "bad key {KEY}"}}'.encode())
    with pytest.raises(Exception, match="clave de BuiltWith rechazada") as exc:
        await run_builtwith()
    assert KEY not in str(exc.value)


@pytest.mark.parametrize("status", [402, 429])
@respx.mock
async def test_quota_is_source_quota(status: int) -> None:
    _mock(status, body=b'{"error":"Rate limit exceeded"}', headers={"retry-after": "2"})
    with pytest.raises(QuotaExhausted) as exc:
        await run_builtwith()
    assert exc.value.source == "webtech.builtwith" and exc.value.retry_after == 2.0


@respx.mock
async def test_not_found_and_empty_results_give_nothing() -> None:
    _mock(404, body=b"{}")
    out, ctx = await run_builtwith()
    assert out == [] and any("no tiene datos" in m for _, m in ctx.logs)
    _mock(body={"Results": [], "Errors": []})
    out, ctx = await run_builtwith()
    assert out == [] and any("no tiene tecnologías" in m for _, m in ctx.logs)


@respx.mock
async def test_api_errors_do_not_echo_their_text() -> None:
    _mock(body={"Results": [], "Errors": [{"Message": f"invalid KEY={KEY}", "Code": -4}]})
    with pytest.raises(Exception, match=r"código -4") as exc:
        await run_builtwith()
    assert KEY not in str(exc.value)
    _mock(body={"Errors": ["texto suelto"]})
    with pytest.raises(Exception, match="código desconocido"):
        await run_builtwith()


@pytest.mark.parametrize("body", [b"<html>no es json</html>", b"[1, 2]", b"null", b""])
@respx.mock
async def test_malformed_json(body: bytes) -> None:
    _mock(body=body)
    with pytest.raises(Exception, match="BuiltWith"):
        await run_builtwith()


@respx.mock
async def test_other_status_is_reported_without_body() -> None:
    _mock(500, body=f"error interno {KEY}".encode())
    with pytest.raises(Exception, match="BuiltWith respondió 500") as exc:
        await run_builtwith()
    assert KEY not in str(exc.value)


@respx.mock
async def test_hostile_fields_are_ignored_or_capped() -> None:
    weird = [
        7,
        None,
        {"Name": ["lista"]},
        {"Name": ""},
        {"Name": "x" * 1000, "confidence": 5},
        {"Name": "Ok", "confidence": True, "Tag": 3, "Categories": "no lista"},
        {"Name": "Cats", "Categories": [f"c{i}" for i in range(500)], "confidence": 0.5},
        {"Name": "  espacios \n raros\t", "confidence": "1"},
    ]
    paths: list[Any] = [{"Technologies": weird}, "no es objeto", {"Technologies": "no lista"}]
    paths += [{"Technologies": [_tech(f"T{i}") for i in range(200)]} for _ in range(3)]
    _mock(body=_body(paths=paths))
    out, _ = await run_builtwith()
    found = by_name(out)
    assert len(out) == 50  # tope
    assert len(max(found, key=len)) == 128  # nombre recortado
    assert found["x" * 128].properties.get("confidence") is None  # 5 no está entre 0 y 1
    assert "confidence" not in found["Ok"].properties and "categories" not in found["Ok"].properties
    assert len(found["Cats"].properties["categories"]) == 10
    assert found["Cats"].properties["confidence"] == 50
    assert "espacios raros" in found


@respx.mock
async def test_limit_is_respected() -> None:
    _mock(body=_body(*[_tech(f"T{i}") for i in range(20)]))
    out, _ = await run_builtwith(limit=5)
    assert len(out) == 5
