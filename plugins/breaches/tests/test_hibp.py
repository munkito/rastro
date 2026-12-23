"""Have I Been Pwned (API v3): contrato, minimización, clave, errores y privacidad del correo."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from rastro_sdk import InEntity, TransformSpec
from rastro_sdk.errors import QuotaExhausted
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
HIBP_EMAIL = "breaches.hibp.email"
HIBP_PASTES = "breaches.hibp.pastes"
MAIL = "ana.ruiz@ejemplo.example"
KEY = "0123456789abcdef0123456789abcdef"
API = "https://haveibeenpwned.com/api/v3"
BREACHES = f"{API}/breachedaccount/ana.ruiz%40ejemplo.example"
PASTES = f"{API}/pasteaccount/ana.ruiz%40ejemplo.example"
SECRET = "hunter2-contraseña-filtrada"
HASH = "5f4dcc3b5aa765d61d8327deb882cf99"
_SPECS: dict[str, TransformSpec] = {}

# Respuesta grabada que trae de más: contraseñas, hashes, el correo y campos fuera de la lista.
LEAKY = [
    {
        "Name": "Adobe",
        "Title": "Adobe",
        "Domain": "adobe.com",
        "BreachDate": "2013-10-04",
        "AddedDate": "2013-12-04T00:00:00Z",
        "ModifiedDate": "2022-05-15T23:52:49Z",
        "PwnCount": 152445165,
        "Description": (
            '<p>En octubre de 2013, <a href="https://evil.example/x?k=1">Adobe</a> sufrió una '
            "filtración.</p><script>alert(1)</script><style>p{x:y}</style>"
            "<b>Contraseñas</b> &amp; pistas en https://evil.example/leak"
        ),
        "LogoPath": "https://haveibeenpwned.com/Content/Images/PwnedLogos/Adobe.png",
        "DataClasses": ["Email addresses", "Password hints", "Passwords", "Passwords"],
        "IsVerified": True,
        "IsFabricated": False,
        "IsSensitive": False,
        "IsRetired": False,
        "IsSpamList": False,
        "IsMalware": False,
        "IsSubscriptionFree": False,
        "IsStealerLog": False,
        "Password": SECRET,
        "PasswordHash": HASH,
        "Email": MAIL,
        "Passwords": [SECRET],
    },
    {
        "Name": "Canva",
        "BreachDate": "no-es-fecha",
        "PwnCount": True,
        "IsVerified": "yes",
        "IsSensitive": True,
        "DataClasses": "no-es-lista",
    },
    {"Name": "adobe"},
    {"Title": "sin nombre"},
    7,
]
LEAKY_PASTES = [
    {
        "Source": "Pastebin",
        "Id": "8Q0BvKD8",
        "Title": "Volcado de correos",
        "Date": "2014-03-04T19:14:54Z",
        "EmailCount": 139,
        "Content": SECRET,
        "Password": SECRET,
        "Email": MAIL,
    },
    {"Source": "Pastie", "Id": "42", "Title": None, "Date": None, "EmailCount": -3},
    {"Source": "Pastebin", "Id": "8Q0BvKD8"},
    {"Id": "sin-fuente"},
    "basura",
]


def spec(tid: str = HIBP_EMAIL) -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


async def hibp_run(
    tid: str = HIBP_EMAIL, value: str = MAIL, *, key: str | None = KEY, limit: int = 12
) -> tuple[list[Any], FakeContext, list[bytes]]:
    s = spec(tid)
    bodies: list[bytes] = []
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=limit, settings=s.settings_defaults(), http=http, api_key=key)
        original = ctx.raw

        def keep(body: bytes, url: str) -> str:
            bodies.append(body)
            return original(body, url)

        ctx.raw = keep  # type: ignore[method-assign]
        out = await s.func(InEntity("rastro.EmailAddress", value, {}, "e1"), ctx)
    return list(out), ctx, bodies


def everything(out: list[Any], ctx: FakeContext, bodies: list[bytes]) -> str:
    seen = [(o.type_id, o.value, o.link_label, o.properties) for o in out]
    return json.dumps([seen, ctx.logs, ctx.raws, [b.decode() for b in bodies]], default=str)


@pytest.mark.parametrize("tid", [HIBP_EMAIL, HIBP_PASTES])
def test_spec(tid: str) -> None:
    s = spec(tid)
    assert s.personal_data is True and s.active is False and s.source_id == "hibp"
    assert s.requires_api_key == "hibp" and s.cache_ttl == 86400 and s.rate_limit == "10/m"
    assert s.inputs == ("rastro.EmailAddress",)
    text = s.disclaimer or ""
    assert "de pago" in text and "Australia" in text and "Have I Been Pwned" in text


def test_outputs() -> None:
    assert spec(HIBP_EMAIL).outputs == ("rastro.Breach",)
    assert spec(HIBP_PASTES).outputs == ("rastro.Document",)


def test_manifest_source() -> None:
    src = {s["id"]: s for s in load_manifest(PKG).manifest["sources"]}["hibp"]
    assert src["auth"] == "api_key" and src["attribution_required"] is True
    assert "Have I Been Pwned" in src["attribution"] and "CC BY 4.0" in src["license"]
    assert src["key_url"] == "https://haveibeenpwned.com/API/Key"
    assert src["key_check"]["auth"] == {"in": "header", "name": "hibp-api-key"}
    assert src["key_check"]["url"] == f"{API}/subscription/status"
    assert src["key_check"]["rejected"] == [401] and src["test_call"] == HIBP_EMAIL


@respx.mock
async def test_breaches_minimized_and_key_in_header_only() -> None:
    route = respx.get(BREACHES).mock(return_value=httpx.Response(200, json=LEAKY))
    out, ctx, bodies = await hibp_run()
    req = route.calls.last.request
    assert req.headers["hibp-api-key"] == KEY and req.url.params["truncateResponse"] == "false"
    assert KEY not in str(req.url)
    assert [(o.type_id, o.value, o.link_label) for o in out] == [
        ("rastro.Breach", "Adobe", "expuesto en"),
        ("rastro.Breach", "Canva", "expuesto en"),
    ]
    adobe = out[0].properties
    assert adobe == {
        "name": "Adobe",
        "title": "Adobe",
        "domain": "adobe.com",
        "breach_date": "2013-10-04",
        "added_date": "2013-12-04",
        "pwn_count": 152445165,
        "data_classes": ["Email addresses", "Password hints", "Passwords"],
        "verified": True,
        "sensitive": False,
        "description": adobe["description"],
    }
    assert out[1].properties == {"name": "Canva", "sensitive": True, "verified": False}
    blob = everything(out, ctx, bodies)
    for forbidden in (SECRET, HASH, MAIL, "ana.ruiz", KEY, "evil.example", "LogoPath"):
        assert forbidden not in blob
    assert ctx.raws and ctx.raws[0][1] == f"{API}/breachedaccount/{{correo}}"


@respx.mock
async def test_description_is_plain_text() -> None:
    respx.get(BREACHES).mock(return_value=httpx.Response(200, json=LEAKY))
    out, _, _ = await run_breaches()
    text = out[0].properties["description"]
    assert text.startswith("En octubre de 2013, Adobe sufrió una filtración.")
    assert "Contraseñas & pistas" in text
    for bad in ("<", ">", "alert", "p{x:y}", "http", "href"):
        assert bad not in text


async def run_breaches(**kw: Any) -> tuple[list[Any], FakeContext, list[bytes]]:
    return await hibp_run(HIBP_EMAIL, **kw)


@respx.mock
async def test_description_trimmed_and_cleaned() -> None:
    long = "<p>" + "a" * 900 + "</p>"
    hidden = "x‮y​z\x07w"
    row = [{"Name": "N‮ame\x00", "Description": long, "Title": hidden}]
    respx.get(BREACHES).mock(return_value=httpx.Response(200, json=row))
    out, _, _ = await run_breaches()
    assert out[0].value == "Name" and len(out[0].properties["description"]) == 500
    assert out[0].properties["title"] == "xyz w"


@respx.mock
async def test_data_classes_trimmed() -> None:
    row = [{"Name": "X", "DataClasses": [f"clase {i} " + "z" * 200 for i in range(90)]}]
    respx.get(BREACHES).mock(return_value=httpx.Response(200, json=row))
    out, _, _ = await run_breaches()
    classes = out[0].properties["data_classes"]
    assert len(classes) == 40 and all(len(c) <= 80 for c in classes)


@respx.mock
async def test_limit_applies() -> None:
    rows = [{"Name": f"B{i}"} for i in range(30)]
    respx.get(BREACHES).mock(return_value=httpx.Response(200, json=rows))
    out, ctx, _ = await run_breaches(limit=3)
    assert [o.value for o in out] == ["B0", "B1", "B2"]
    assert "30" in ctx.logs[-1][1]


@respx.mock
@pytest.mark.parametrize("key", [None, "", "   "])
@pytest.mark.parametrize("tid", [HIBP_EMAIL, HIBP_PASTES])
async def test_missing_key_fails_without_request(tid: str, key: str | None) -> None:
    route = respx.get(url__regex=r".*").mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(Exception, match="falta la clave de Have I Been Pwned"):
        await hibp_run(tid, key=key)
    assert route.call_count == 0


@respx.mock
async def test_malformed_key_fails_without_request_or_echo() -> None:
    route = respx.get(url__regex=r".*").mock(return_value=httpx.Response(200, json=[]))
    bad = "abc\r\nX-Evil: 1"
    with pytest.raises(Exception, match="formato") as exc:
        await run_breaches(key=bad)
    assert "Evil" not in str(exc.value) and route.call_count == 0


@respx.mock
async def test_404_is_empty_with_log() -> None:
    respx.get(BREACHES).mock(return_value=httpx.Response(404))
    out, ctx, _ = await run_breaches()
    assert out == [] and ctx.logs and MAIL not in json.dumps(ctx.logs)


@respx.mock
@pytest.mark.parametrize(
    ("code", "text"),
    [
        (401, "clave de Have I Been Pwned rechazada"),
        (403, "User-Agent"),
        (503, "no está disponible"),
    ],
)
async def test_error_statuses(code: int, text: str) -> None:
    respx.get(BREACHES).mock(return_value=httpx.Response(code, text=f"{KEY} {MAIL}"))
    with pytest.raises(Exception, match=text) as exc:
        await run_breaches()
    assert KEY not in str(exc.value) and MAIL not in str(exc.value)


@respx.mock
@pytest.mark.parametrize(
    ("header", "expected"),
    [("30", 30.0), ("999999999", 86400.0), ("x", None), ("-5", 0.0), ("nan", None)],
)
async def test_429_retry_after(header: str, expected: float | None) -> None:
    respx.get(BREACHES).mock(return_value=httpx.Response(429, headers={"Retry-After": header}))
    with pytest.raises(QuotaExhausted) as exc:
        await run_breaches()
    assert exc.value.retry_after == expected


@respx.mock
async def test_429_without_header() -> None:
    respx.get(BREACHES).mock(return_value=httpx.Response(429))
    with pytest.raises(QuotaExhausted) as exc:
        await run_breaches()
    assert exc.value.retry_after is None


@respx.mock
@pytest.mark.parametrize("body", [b"{no json", b"[1, 2", b"", b"{}", b'"texto"'])
async def test_broken_or_unexpected_json(body: bytes) -> None:
    respx.get(BREACHES).mock(return_value=httpx.Response(200, content=body))
    if body in (b"{}", b'"texto"'):
        out, _, _ = await run_breaches()
        assert out == []
        return
    with pytest.raises(Exception, match="JSON válido"):
        await run_breaches()


@respx.mock
async def test_huge_response_refused() -> None:
    big = b"[" + b'{"Name":"x"},' * 400_000 + b'{"Name":"y"}]'
    respx.get(BREACHES).mock(return_value=httpx.Response(200, content=big))
    with pytest.raises(Exception, match="demasiado grande"):
        await run_breaches()


@respx.mock
async def test_deeply_nested_json_is_a_clean_error() -> None:
    respx.get(BREACHES).mock(return_value=httpx.Response(200, content=b"[" * 100_000))
    with pytest.raises(Exception, match="JSON válido"):
        await run_breaches()


@respx.mock
async def test_network_error_does_not_leak() -> None:
    respx.get(BREACHES).mock(side_effect=httpx.ConnectError(f"fallo {MAIL} {KEY}"))
    with pytest.raises(Exception, match="no responde") as exc:
        await run_breaches()
    assert MAIL not in str(exc.value) and KEY not in str(exc.value)


@respx.mock
@pytest.mark.parametrize(
    "value",
    [
        "no-es-correo",
        "a@b",
        "a b@x.example",
        "a@x.example/../admin",
        "a@x.example?key=1",
        "a@x.example#f",
        "a%40x@y.example",
        "a\\b@x.example",
        "\n",
        "a@@x.example",
        "a@x.example\nX-Evil: 1",
        "x" * 300 + "@ejemplo.example",
        "ñ@ejemplo.example‮",
    ],
)
@pytest.mark.parametrize("tid", [HIBP_EMAIL, HIBP_PASTES])
async def test_hostile_email_rejected_without_request(tid: str, value: str) -> None:
    route = respx.get(url__regex=r".*").mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(Exception, match="correo válida") as exc:
        await hibp_run(tid, value)
    assert KEY not in str(exc.value) and route.call_count == 0


@respx.mock
async def test_email_is_escaped_in_path() -> None:
    route = respx.get(url__regex=r".*breachedaccount.*").mock(
        return_value=httpx.Response(200, json=[])
    )
    await run_breaches(value="a+b.c@ejemplo.example")
    assert str(route.calls.last.request.url).startswith(f"{API}/breachedaccount/a%2Bb.c%40ejemplo")


@respx.mock
async def test_pastes_minimized() -> None:
    route = respx.get(PASTES).mock(return_value=httpx.Response(200, json=LEAKY_PASTES))
    out, ctx, bodies = await hibp_run(HIBP_PASTES)
    assert route.calls.last.request.headers["hibp-api-key"] == KEY
    assert [(o.type_id, o.value, o.link_label) for o in out] == [
        ("rastro.Document", "Pastebin/8Q0BvKD8", "aparece en"),
        ("rastro.Document", "Pastie/42", "aparece en"),
    ]
    assert out[0].properties == {
        "source": "Pastebin",
        "paste_id": "8Q0BvKD8",
        "title": "Volcado de correos",
        "date": "2014-03-04",
        "email_count": 139,
    }
    assert out[1].properties == {"source": "Pastie", "paste_id": "42"}
    blob = everything(out, ctx, bodies)
    for forbidden in ("Content", "Password", SECRET, MAIL, "ana.ruiz", KEY):
        assert forbidden not in blob
    assert ctx.raws[0][1] == f"{API}/pasteaccount/{{correo}}"


@respx.mock
async def test_pastes_404_and_errors() -> None:
    respx.get(PASTES).mock(return_value=httpx.Response(404))
    out, ctx, _ = await hibp_run(HIBP_PASTES)
    assert out == [] and ctx.logs
    respx.get(PASTES).mock(return_value=httpx.Response(401))
    with pytest.raises(Exception, match="rechazada"):
        await hibp_run(HIBP_PASTES)
    respx.get(PASTES).mock(return_value=httpx.Response(429, headers={"Retry-After": "7"}))
    with pytest.raises(QuotaExhausted):
        await hibp_run(HIBP_PASTES)


@respx.mock
async def test_pastes_limit_and_broken_json() -> None:
    rows = [{"Source": "Pastebin", "Id": str(i)} for i in range(30)]
    respx.get(PASTES).mock(return_value=httpx.Response(200, json=rows))
    out, _, _ = await hibp_run(HIBP_PASTES, limit=2)
    assert len(out) == 2
    respx.get(PASTES).mock(return_value=httpx.Response(200, content=b"<html>"))
    with pytest.raises(Exception, match="JSON válido"):
        await hibp_run(HIBP_PASTES)
