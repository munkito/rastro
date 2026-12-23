"""Hunter.io: domain-search y email-verifier con respuestas grabadas que traen de más."""

import json
from typing import Any

import httpx
import pytest
import respx
from contacts_tests_helpers import KEY, dump, pairs, run

from rastro_sdk.errors import QuotaExhausted

DOM = "contacts.hunter.domain"
VER = "contacts.hunter.verify"
SEARCH = "https://api.hunter.io/v2/domain-search"
VERIFY = "https://api.hunter.io/v2/email-verifier"
PHONE, LINKEDIN, TWITTER = "+34 600 123 456", "ana-ruiz-linkedin", "ana_ruiz_tw"
SRC_URL = "https://intranet.ejemplo.example/secreto/ana"
BODY: dict[str, Any] = {
    "data": {
        "domain": "ejemplo.example",
        "emails": [
            {
                "value": "Ana.Ruiz@Ejemplo.example",
                "type": "personal",
                "confidence": 94,
                "first_name": "Ana",
                "last_name": "Ruiz",
                "position": "CTO",
                "phone_number": PHONE,
                "linkedin": LINKEDIN,
                "twitter": TWITTER,
                "sources": [{"domain": "x.example", "uri": SRC_URL}, {"uri": SRC_URL + "2"}],
                "verification": {"status": "valid", "date": "2026-01-01"},
            },
            {
                "value": "info@ejemplo.example",
                "type": "generic",
                "confidence": 80,
                "first_name": None,
                "last_name": None,
                "sources": [],
                "verification": {"status": None},
            },
            {"value": "no-es-correo", "type": "personal"},
            {"value": "ana.ruiz@ejemplo.example", "type": "personal"},
            "basura",
        ],
    },
    "meta": {"results": 4, "limit": 12},
}


@respx.mock
async def test_emails_and_persons_with_minimized_properties() -> None:
    route = respx.get(SEARCH).mock(return_value=httpx.Response(200, json=BODY))
    out, _ = await run(DOM, "rastro.Domain", "ejemplo.example")
    assert pairs(out) == [
        ("rastro.EmailAddress", "ana.ruiz@ejemplo.example"),
        ("rastro.Person", "Ana Ruiz"),
        ("rastro.EmailAddress", "info@ejemplo.example"),
    ]
    by = {(e.type_id, e.value): e for e in out}
    assert by[("rastro.EmailAddress", "ana.ruiz@ejemplo.example")].properties == {
        "confidence": 94,
        "type": "personal",
        "position": "CTO",
        "sources_count": 2,
        "verification_status": "valid",
    }
    assert by[("rastro.EmailAddress", "info@ejemplo.example")].properties == {
        "confidence": 80,
        "type": "generic",
        "sources_count": 0,
    }
    person = by[("rastro.Person", "Ana Ruiz")]
    assert person.properties.get("email") == "ana.ruiz@ejemplo.example"
    req = route.calls.last.request
    assert req.headers["X-API-KEY"] == KEY and KEY not in str(req.url)
    assert req.url.params["domain"] == "ejemplo.example" and req.url.params["limit"] == "12"


@respx.mock
async def test_minimization_nothing_extra_leaks() -> None:
    respx.get(SEARCH).mock(return_value=httpx.Response(200, json=BODY))
    out, ctx = await run(DOM, "rastro.Domain", "ejemplo.example")
    everything = dump(out, ctx)
    for leaked in (PHONE, LINKEDIN, TWITTER, SRC_URL, "intranet", "x.example", KEY):
        assert leaked not in everything
    assert ctx.raws and ctx.raws[0][1] == "https://api.hunter.io/v2/domain-search?domain={dominio}"


@respx.mock
async def test_limit_is_capped_at_100_in_the_request_and_respected_in_output() -> None:
    rows = [{"value": f"u{i}@ejemplo.example", "type": "generic"} for i in range(30)]
    route = respx.get(SEARCH).mock(
        return_value=httpx.Response(200, json={"data": {"emails": rows}})
    )
    out, _ = await run(DOM, "rastro.Domain", "ejemplo.example", limit=500)
    assert route.calls.last.request.url.params["limit"] == "100" and len(out) == 30
    out, _ = await run(DOM, "rastro.Domain", "ejemplo.example", limit=5)
    assert len(out) == 5 and route.calls.last.request.url.params["limit"] == "5"


@pytest.mark.parametrize("bad", ["", "a b.com", "evil..com", "http://x.com", "x.com\n", "-a.com"])
@respx.mock
async def test_bad_domain_fails_without_request(bad: str) -> None:
    with pytest.raises(Exception, match="dominio"):
        await run(DOM, "rastro.Domain", bad)
    assert respx.calls.call_count == 0


@pytest.mark.parametrize("key", [None, "", "   "])
@respx.mock
async def test_missing_key_fails_without_request(key: str | None) -> None:
    with pytest.raises(Exception, match="falta la clave de Hunter"):
        await run(DOM, "rastro.Domain", "ejemplo.example", key=key)
    with pytest.raises(Exception, match="falta la clave de Hunter"):
        await run(VER, "rastro.EmailAddress", "a@ejemplo.example", key=key)
    assert respx.calls.call_count == 0


@respx.mock
async def test_hostile_texts_are_cleaned() -> None:
    rows = [
        {
            "value": "a@ejemplo.example",
            "type": "personal",
            "first_name": "An‮a\x00",
            "last_name": "Ru​iz",
            "position": "C\x07TO⁦",
        },
        {"value": "b‮@ejemplo.example"},
        {"value": "c d@ejemplo.example"},
    ]
    respx.get(SEARCH).mock(return_value=httpx.Response(200, json={"data": {"emails": rows}}))
    out, ctx = await run(DOM, "rastro.Domain", "ejemplo.example")
    assert pairs(out) == [
        ("rastro.EmailAddress", "a@ejemplo.example"),
        ("rastro.Person", "Ana Ruiz"),
    ]
    assert out[0].properties["position"] == "C TO"
    assert "‮" not in dump(out, ctx)


@respx.mock
async def test_odd_numbers_and_statuses_are_dropped() -> None:
    rows = [
        {
            "value": "a@ejemplo.example",
            "type": "weird",
            "confidence": 900,
            "verification": {"status": "<script>"},
        },
        {"value": "b@ejemplo.example", "confidence": True},
    ]
    respx.get(SEARCH).mock(return_value=httpx.Response(200, json={"data": {"emails": rows}}))
    out, _ = await run(DOM, "rastro.Domain", "ejemplo.example")
    assert [e.properties for e in out] == [{"sources_count": 0}, {"sources_count": 0}]


@respx.mock
@pytest.mark.parametrize("body", [[], "x", {"data": []}, {"data": {"emails": "x"}}, {}])
async def test_unexpected_shapes_give_no_results(body: Any) -> None:
    respx.get(SEARCH).mock(return_value=httpx.Response(200, json=body))
    out, _ = await run(DOM, "rastro.Domain", "ejemplo.example")
    assert out == []


# --- verify ---


@respx.mock
async def test_verify_adds_status_and_score() -> None:
    route = respx.get(VERIFY).mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "email": "a@ejemplo.example",
                    "status": "valid",
                    "score": 91,
                    "sources": [{"uri": SRC_URL}],
                    "smtp_server": True,
                }
            },
        )
    )
    out, ctx = await run(VER, "rastro.EmailAddress", "a@ejemplo.example")
    assert pairs(out) == [("rastro.EmailAddress", "a@ejemplo.example")]
    assert out[0].properties == {"hunter_status": "valid", "hunter_score": 91}
    req = route.calls.last.request
    assert req.headers["X-API-KEY"] == KEY and KEY not in str(req.url)
    assert SRC_URL not in dump(out, ctx)
    assert ctx.raws and all("ejemplo" not in u and "a@" not in u for _, u in ctx.raws)
    assert ctx.raws[0][1].endswith("{correo}")


@pytest.mark.parametrize("code", [202, 222])
@respx.mock
async def test_verify_in_progress_or_retry_is_said_not_invented(code: int) -> None:
    respx.get(VERIFY).mock(return_value=httpx.Response(code, json={"data": {"status": "valid"}}))
    with pytest.raises(Exception, match=str(code)) as err:
        await run(VER, "rastro.EmailAddress", "a@ejemplo.example")
    assert "más tarde" in str(err.value) and "a@ejemplo" not in str(err.value)


@pytest.mark.parametrize("bad", ["", "sin-arroba", "a b@c.example", "a@@c.example", "a@b"])
@respx.mock
async def test_verify_bad_email_fails_without_request(bad: str) -> None:
    with pytest.raises(Exception, match="correo"):
        await run(VER, "rastro.EmailAddress", bad)
    assert respx.calls.call_count == 0


@respx.mock
async def test_verify_without_known_status_is_an_error() -> None:
    respx.get(VERIFY).mock(return_value=httpx.Response(200, json={"data": {"status": "rare"}}))
    with pytest.raises(Exception, match="estado"):
        await run(VER, "rastro.EmailAddress", "a@ejemplo.example")


# --- errores comunes ---


@pytest.mark.parametrize("code", [401, 403])
@respx.mock
async def test_rejected_key(code: int) -> None:
    respx.get(SEARCH).mock(return_value=httpx.Response(code, json={"errors": [{"id": "x"}]}))
    with pytest.raises(Exception, match="clave de Hunter rechazada") as err:
        await run(DOM, "rastro.Domain", "ejemplo.example")
    assert KEY not in str(err.value)


@respx.mock
async def test_429_is_source_quota() -> None:
    respx.get(SEARCH).mock(return_value=httpx.Response(429, headers={"Retry-After": "30"}))
    with pytest.raises(QuotaExhausted) as err:
        await run(DOM, "rastro.Domain", "ejemplo.example")
    assert err.value.source == "contacts.hunter" and err.value.retry_after == 30
    respx.get(SEARCH).mock(return_value=httpx.Response(429, headers={"Retry-After": "nan"}))
    with pytest.raises(QuotaExhausted) as err:
        await run(DOM, "rastro.Domain", "ejemplo.example")
    assert err.value.retry_after is None


@respx.mock
async def test_broken_json_oversized_and_server_errors() -> None:
    respx.get(SEARCH).mock(return_value=httpx.Response(200, text="<html>"))
    with pytest.raises(Exception, match="JSON"):
        await run(DOM, "rastro.Domain", "ejemplo.example")
    big = json.dumps({"data": {"emails": []}, "pad": "x" * (1024 * 1024 + 10)})
    respx.get(SEARCH).mock(return_value=httpx.Response(200, text=big))
    with pytest.raises(Exception, match="demasiado grande"):
        await run(DOM, "rastro.Domain", "ejemplo.example")
    respx.get(SEARCH).mock(return_value=httpx.Response(500))
    with pytest.raises(Exception, match="respondió 500"):
        await run(DOM, "rastro.Domain", "ejemplo.example")


@respx.mock
async def test_network_errors_never_carry_key_or_email() -> None:
    respx.get(VERIFY).mock(side_effect=httpx.ConnectError(f"boom {KEY} a@ejemplo.example"))
    with pytest.raises(Exception, match="no se pudo contactar") as err:
        await run(VER, "rastro.EmailAddress", "a@ejemplo.example")
    assert KEY not in str(err.value) and "ejemplo" not in str(err.value)
    assert err.value.__cause__ is None and err.value.__suppress_context__
