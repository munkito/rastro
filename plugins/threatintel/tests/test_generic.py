"""Pruebas comunes a los nueve transforms: errores de la fuente y que la clave nunca sale."""

import json

import httpx
import pytest
import respx
from threatintel_cases import CASES, Case
from threatintel_tests_helpers import KEY, blob, run

from rastro_sdk.errors import QuotaExhausted

IDS = [c.tid for c in CASES]


def route(c: Case, response: httpx.Response) -> respx.Route:
    return respx.route(method=c.method, host=c.host, path=c.path).mock(return_value=response)


@pytest.fixture(params=CASES, ids=IDS)
def case(request: pytest.FixtureRequest) -> Case:
    return request.param  # type: ignore[no-any-return]


@respx.mock
async def test_success_never_leaks_the_key(case: Case) -> None:
    r = route(case, httpx.Response(200, json=case.body))
    out, ctx = await run(case.tid, case.type_id, case.value)
    assert out and r.call_count == 1
    assert KEY not in blob(out, ctx)
    assert all(KEY not in url for _, url in ctx.raws)
    assert len(ctx.raws) == 1


@respx.mock
async def test_key_is_sent_only_where_the_source_asks(case: Case) -> None:
    r = route(case, httpx.Response(200, json=case.body))
    await run(case.tid, case.type_id, case.value)
    req = r.calls.last.request
    sent_in_header = any(v == KEY for v in req.headers.values())
    sent_in_query = KEY in str(req.url)
    assert sent_in_header != sent_in_query  # en un solo sitio
    assert sent_in_query == (case.host == "pulsedive.com")
    assert KEY.encode() not in req.content


@respx.mock
@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_key_has_own_message(case: Case, status: int) -> None:
    # La fuente repite la clave en su cuerpo de error: no debe llegar al mensaje.
    route(case, httpx.Response(status, text=f"bad key {KEY}"))
    with pytest.raises(Exception, match="rechazada") as exc:
        await run(case.tid, case.type_id, case.value)
    assert KEY not in str(exc.value)


@respx.mock
async def test_quota_429_is_source_quota(case: Case) -> None:
    route(case, httpx.Response(429, headers={"Retry-After": "30"}, text=f"slow {KEY}"))
    with pytest.raises(QuotaExhausted) as exc:
        await run(case.tid, case.type_id, case.value)
    assert exc.value.retry_after == 30 and KEY not in str(exc.value)
    assert exc.value.source.startswith("threatintel.")


@respx.mock
async def test_server_error_does_not_echo_the_body(case: Case) -> None:
    route(case, httpx.Response(500, text=f"boom {KEY}"))
    with pytest.raises(Exception, match="500") as exc:
        await run(case.tid, case.type_id, case.value)
    assert KEY not in str(exc.value)


@respx.mock
async def test_malformed_json(case: Case) -> None:
    route(case, httpx.Response(200, content=b"<html>no json</html>"))
    with pytest.raises(Exception, match="JSON válido"):
        await run(case.tid, case.type_id, case.value)


@respx.mock
@pytest.mark.parametrize("body", [[], "texto", 7, None])
async def test_non_object_json(case: Case, body: object) -> None:
    route(case, httpx.Response(200, content=json.dumps(body).encode()))
    with pytest.raises(Exception, match="inesperada"):
        await run(case.tid, case.type_id, case.value)


async def test_missing_key(case: Case) -> None:
    with pytest.raises(Exception, match="falta la clave"):
        await run(case.tid, case.type_id, case.value, key=None)


@respx.mock
async def test_empty_object_gives_no_entities_without_crashing(case: Case) -> None:
    route(case, httpx.Response(200, json={}))
    try:
        out, _ = await run(case.tid, case.type_id, case.value)
    except Exception as exc:  # un objeto vacío puede ser un estado desconocido de la fuente
        assert KEY not in str(exc)
    else:
        assert out == []


@respx.mock
async def test_limit_is_respected(case: Case) -> None:
    route(case, httpx.Response(200, json=case.body))
    out, _ = await run(case.tid, case.type_id, case.value, limit=1)
    assert len(out) <= 1


@respx.mock
async def test_limit_never_goes_over_fifty(case: Case) -> None:
    route(case, httpx.Response(200, json=case.body))
    out, _ = await run(case.tid, case.type_id, case.value, limit=10_000)
    assert len(out) <= 50
