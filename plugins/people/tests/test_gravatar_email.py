"""Gravatar: minimización, correo fuera de URL/log/raw, clave opcional, errores y URL hostiles."""

import hashlib

import httpx
import pytest
import respx
from people_tests_helpers import GRAVATAR, GRAVATAR_TID, by_type, everything, failure, run

from rastro_sdk.errors import QuotaExhausted

EMAIL = "Ana.Ruiz@Ejemplo.example"
HASH = hashlib.sha256(EMAIL.strip().lower().encode()).hexdigest()
URL = f"{GRAVATAR}{HASH}"
PROFILE = {
    "hash": HASH,
    "display_name": "Ana Ruiz",
    "profile_url": "https://gravatar.com/anaruiz",
    "avatar_url": f"https://0.gravatar.com/avatar/{HASH}",
    "avatar_alt_text": "foto de Ana",
    "location": "Madrid, España",
    "description": "d" * 500,
    "job_title": "Ingeniera",
    "company": "Acme",
    "pronouns": "ella",
    "pronunciation": "ana",
    "verified_accounts": [
        {"service_type": "github", "service_label": "GitHub", "url": "https://github.com/anaruiz"},
        {
            "service_type": "mastodon",
            "service_label": "Mastodon",
            "url": "http://mast.example/@ana",
        },
        {"service_type": "x", "service_label": "X", "url": "javascript:alert(1)"},
        {"service_type": "tumblr", "service_label": "Tumblr", "url": "https://ana.tumblr.com/"},
    ],
    "first_name": "Ana María",
    "last_name": "Ruiz Pérez",
    "contact_info": {"email": "privado@ejemplo.example", "phone": "+34600000000"},
    "payments": {"links": [{"label": "Paga", "url": "https://pay.example/ana"}]},
    "links": [{"label": "Tienda", "url": "https://shop.example/ana"}],
    "gallery": [{"url": "https://g.example/1.jpg"}],
    "interests": [{"id": 1, "name": "vela"}],
}


def _mock(body: object = PROFILE, status: int = 200) -> respx.Route:
    return respx.get(URL).mock(return_value=httpx.Response(status, json=body))


@respx.mock
async def test_profile_becomes_person_profiles_and_location() -> None:
    _mock()
    out, _ = await run(GRAVATAR_TID, "rastro.EmailAddress", EMAIL)
    person = by_type(out, "rastro.Person")[0]
    assert person.value == "Ana Ruiz"
    assert person.properties == {
        "full_name": "Ana Ruiz",
        "profile_url": "https://gravatar.com/anaruiz",
        "avatar_url": f"https://0.gravatar.com/avatar/{HASH}",
        "job_title": "Ingeniera",
        "company": "Acme",
        "pronouns": "ella",
        "description": "d" * 300,
    }
    profiles = [
        (o.properties["platform"], o.properties["handle"])
        for o in by_type(out, "rastro.SocialProfile")
    ]
    assert profiles == [
        ("gravatar", "anaruiz"),
        ("github", "anaruiz"),
        ("tumblr", "ana.tumblr.com"),
    ]
    assert by_type(out, "rastro.Location")[0].value == "Madrid, España"
    assert set(by_type(out, "rastro.Location")[0].properties) == {"name"}


@respx.mock
async def test_never_emits_contact_payments_links_gallery_or_names() -> None:
    _mock()
    out, ctx = await run(GRAVATAR_TID, "rastro.EmailAddress", EMAIL)
    blob = everything(out, ctx)
    for leaked in (
        "privado@",
        "+34600",
        "pay.example",
        "shop.example",
        "g.example",
        "Ana María",
        "Pérez",
        "vela",
        "pronunciation",
        "mast.example",
        "javascript",
    ):
        assert leaked not in blob


@respx.mock
async def test_email_never_in_url_log_raw_or_error() -> None:
    route = _mock()
    out, ctx = await run(GRAVATAR_TID, "rastro.EmailAddress", EMAIL)
    assert "ejemplo" not in str(route.calls.last.request.url).lower()
    blob = everything(out, ctx).lower()
    assert "ana.ruiz" not in blob and "ejemplo.example" not in blob
    assert len(ctx.raws) == 1
    assert ctx.raws[0][1] == "https://api.gravatar.com/v3/profiles/{sha256}"
    assert HASH not in ctx.raws[0][1]
    respx.get(URL).mock(return_value=httpx.Response(500))
    exc = await failure(GRAVATAR_TID, "rastro.EmailAddress", EMAIL)
    assert "ejemplo" not in str(exc).lower() and HASH not in str(exc)
    respx.get(URL).mock(side_effect=httpx.ConnectError(f"fallo con {EMAIL}"))
    assert "ejemplo" not in str(await failure(GRAVATAR_TID, "rastro.EmailAddress", EMAIL)).lower()


@respx.mock
async def test_profile_without_display_name_still_gives_profile_links() -> None:
    _mock({"hash": HASH, "profile_url": "https://gravatar.com/anaruiz", "display_name": ""})
    out, _ = await run(GRAVATAR_TID, "rastro.EmailAddress", EMAIL)
    assert [o.type_id for o in out] == ["rastro.SocialProfile"]


@respx.mock
async def test_key_header_only_when_there_is_a_key() -> None:
    route = _mock()
    await run(GRAVATAR_TID, "rastro.EmailAddress", EMAIL)
    assert "authorization" not in route.calls.last.request.headers
    out, ctx = await run(GRAVATAR_TID, "rastro.EmailAddress", EMAIL, key="grav_SECRET123")
    assert route.calls.last.request.headers["authorization"] == "Bearer grav_SECRET123"
    assert "grav_SECRET123" not in everything(out, ctx) + str(route.calls.last.request.url)


@respx.mock
async def test_404_means_no_profile_401_and_quota() -> None:
    _mock({}, 404)
    out, ctx = await run(GRAVATAR_TID, "rastro.EmailAddress", EMAIL)
    assert out == [] and ctx.logs
    _mock({}, 401)
    exc = await failure(GRAVATAR_TID, "rastro.EmailAddress", EMAIL, key="grav_SECRET123")
    assert type(exc).__name__ == "SourceError" and "grav_SECRET123" not in str(exc)
    respx.get(URL).mock(return_value=httpx.Response(429, headers={"retry-after": "120"}, json={}))
    exc = await failure(GRAVATAR_TID, "rastro.EmailAddress", EMAIL)
    assert isinstance(exc, QuotaExhausted) and exc.source == "people.gravatar"
    assert exc.retry_after == 120


@respx.mock
async def test_broken_unexpected_and_huge_responses() -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, content=b"{roto"))
    assert "JSON" in str(await failure(GRAVATAR_TID, "rastro.EmailAddress", EMAIL))
    respx.get(URL).mock(return_value=httpx.Response(200, json="texto"))
    assert "inesperada" in str(await failure(GRAVATAR_TID, "rastro.EmailAddress", EMAIL))
    respx.get(URL).mock(
        return_value=httpx.Response(200, content=b'{"x":"' + b"a" * 2_000_000 + b'"}')
    )
    assert "grande" in str(await failure(GRAVATAR_TID, "rastro.EmailAddress", EMAIL))


@respx.mock
@pytest.mark.parametrize(
    "email",
    [
        "sin-arroba",
        "a b@e.example",
        "a@@e.example",
        "a@e.example\nb@e.example",
        "../a@e.example",
        "a/b@e.example",
        "",
        "a@e",
        "x" * 300 + "@e.example",
        "a@e.example?x=1",
    ],
)
async def test_hostile_email_never_reaches_the_network(email: str) -> None:
    route = respx.get(url__regex=r".*").mock(return_value=httpx.Response(200, json=PROFILE))
    exc = await failure(GRAVATAR_TID, "rastro.EmailAddress", email)
    assert type(exc).__name__ == "SourceError" and "correo válida" in str(exc)
    assert route.call_count == 0


@respx.mock
async def test_hostile_urls_and_texts_in_response() -> None:
    _mock(
        {
            **PROFILE,
            "display_name": "An\u202ea\u200b R\x00uiz",
            "profile_url": "http://gravatar.com/x",
            "avatar_url": "javascript:alert(1)",
            "location": "\u2066Madrid\u2069",
            "verified_accounts": [
                {"service_type": "github", "url": "https://u:p@github.com/x"},
                5,
                {"url": 7},
            ],
        }
    )
    out, ctx = await run(GRAVATAR_TID, "rastro.EmailAddress", EMAIL)
    person = by_type(out, "rastro.Person")[0]
    assert person.value == "Ana R uiz" and "profile_url" not in person.properties
    assert "avatar_url" not in person.properties
    assert not by_type(out, "rastro.SocialProfile")
    assert by_type(out, "rastro.Location")[0].value == "Madrid"
    assert not any(c in everything(out, ctx) for c in "\u202e\u200b\u2066\u2069\x00")


@respx.mock
async def test_limit_is_respected() -> None:
    _mock()
    out, _ = await run(GRAVATAR_TID, "rastro.EmailAddress", EMAIL, limit=2)
    assert len(out) == 2 and out[0].type_id == "rastro.Person"
