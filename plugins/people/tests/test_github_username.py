"""GitHub, perfil: minimización, token opcional, errores, login hostil y texto hostil."""

import httpx
import pytest
import respx
from people_tests_helpers import GH, USER_TID, by_type, everything, failure, run

from rastro_sdk.errors import QuotaExhausted

URL = f"{GH}/users/octocat"
SECRET_MAIL = "perfil.privado@ejemplo.example"
PROFILE = {
    "login": "octocat",
    "id": 583231,
    "name": "The Octocat",
    "company": "@github",
    "blog": "https://octocat.example/blog",
    "location": "San Francisco",
    "email": SECRET_MAIL,
    "hireable": True,
    "twitter_username": "octo_tw",
    "bio": "x" * 400,
    "created_at": "2011-01-25T18:44:36Z",
    "updated_at": "2025-03-01T10:00:00Z",
    "public_repos": 8,
    "followers": 20,
    "following": 9,
    "html_url": "https://github.com/octocat",
    "avatar_url": "https://avatars.githubusercontent.com/u/583231",
    "site_admin": False,
}


def _mock(body: object = PROFILE, status: int = 200) -> respx.Route:
    return respx.get(URL).mock(return_value=httpx.Response(status, json=body))


@respx.mock
async def test_profile_becomes_entities_with_only_the_allowed_data() -> None:
    _mock()
    out, _ = await run(USER_TID, "rastro.Username", "octocat")
    me = out[0]
    assert (me.type_id, me.value) == ("rastro.Username", "octocat")
    assert me.properties["login"] == "octocat" and me.properties["name"] == "The Octocat"
    assert me.properties["company"] == "@github" and me.properties["public_repos"] == 8
    assert me.properties["followers"] == 20 and me.properties["following"] == 9
    assert me.properties["created_at"] == "2011-01-25T18:44:36Z"
    assert me.properties["bio"] == "x" * 300
    assert [(o.type_id, o.value) for o in out[1:]] == [
        ("rastro.Person", "The Octocat"),
        ("rastro.Website", "octocat.example"),
        ("rastro.Organization", "github"),
        ("rastro.Location", "San Francisco"),
        ("rastro.SocialProfile", "octocat"),
    ]
    assert by_type(out, "rastro.Website")[0].properties["url"] == "https://octocat.example/blog"
    social = by_type(out, "rastro.SocialProfile")[0]
    assert social.properties["platform"] == "github"
    assert social.properties["profile_url"] == "https://github.com/octocat"
    loc = by_type(out, "rastro.Location")[0]
    assert set(loc.properties) == {"name"}


@respx.mock
async def test_never_emits_email_hireable_twitter_or_anything_else() -> None:
    _mock()
    out, ctx = await run(USER_TID, "rastro.Username", "octocat")
    blob = everything(out, ctx)
    for leaked in (
        SECRET_MAIL,
        "hireable",
        "octo_tw",
        "583231",
        "avatars.githubusercontent",
        "site_admin",
    ):
        assert leaked not in blob
    assert len(ctx.raws) == 1 and ctx.raws[0][1] == URL


@respx.mock
async def test_alias_input_is_accepted_and_keeps_its_type() -> None:
    _mock()
    out, _ = await run(USER_TID, "rastro.Alias", "octocat")
    assert out[0].type_id == "rastro.Alias"


@respx.mock
async def test_minimal_profile_gives_only_the_entity_and_profile() -> None:
    _mock({"login": "octocat", "html_url": "https://github.com/octocat"})
    out, _ = await run(USER_TID, "rastro.Username", "octocat")
    assert [o.type_id for o in out] == ["rastro.Username", "rastro.SocialProfile"]


@respx.mock
async def test_hostile_urls_are_dropped() -> None:
    for blog in (
        "javascript:alert(1)",
        "http://octocat.example",
        "https://u:p@octocat.example/",
        "https://1.2.3.4/x",
        "//x.example",
    ):
        _mock({**PROFILE, "blog": blog, "html_url": "http://github.com/octocat"})
        out, _ = await run(USER_TID, "rastro.Username", "octocat")
        assert not by_type(out, "rastro.Website"), blog
        assert not by_type(out, "rastro.SocialProfile"), blog


@respx.mock
async def test_text_is_cleaned_of_bidi_and_zero_width() -> None:
    _mock(
        {
            **PROFILE,
            "name": "Ana\u202e\u200bRuiz\n\x07",
            "company": "@\u202eAcme\u200b",
            "location": "\u2066Madrid\u2069",
        }
    )
    out, ctx = await run(USER_TID, "rastro.Username", "octocat")
    assert by_type(out, "rastro.Person")[0].value == "AnaRuiz"
    assert by_type(out, "rastro.Organization")[0].value == "Acme"
    assert by_type(out, "rastro.Location")[0].value == "Madrid"
    assert not any(c in everything(out, ctx) for c in "\u202e\u200b\u2066\u2069")


@respx.mock
async def test_token_header_only_when_there_is_a_key() -> None:
    route = _mock()
    await run(USER_TID, "rastro.Username", "octocat")
    sent = route.calls.last.request.headers
    assert "authorization" not in sent
    assert sent["accept"] == "application/vnd.github+json"
    assert sent["x-github-api-version"] == "2022-11-28"
    out, ctx = await run(USER_TID, "rastro.Username", "octocat", key="ghp_SECRETTOKEN123")
    sent = route.calls.last.request.headers
    assert sent["authorization"] == "Bearer ghp_SECRETTOKEN123"
    assert "ghp_SECRETTOKEN123" not in everything(out, ctx) + str(route.calls.last.request.url)


@respx.mock
async def test_blank_key_is_like_no_key() -> None:
    route = _mock()
    await run(USER_TID, "rastro.Username", "octocat", key="   ")
    assert "authorization" not in route.calls.last.request.headers


@respx.mock
async def test_malformed_key_is_refused_without_echoing_it() -> None:
    _mock()
    exc = await failure(USER_TID, "rastro.Username", "octocat", key="mala\nclave")
    assert type(exc).__name__ == "SourceError" and "mala" not in str(exc)


@respx.mock
async def test_404_is_empty() -> None:
    _mock({"message": "Not Found"}, 404)
    out, ctx = await run(USER_TID, "rastro.Username", "octocat")
    assert out == [] and ctx.logs


@respx.mock
async def test_401_never_leaks_the_token() -> None:
    _mock({"message": "Bad credentials"}, 401)
    exc = await failure(USER_TID, "rastro.Username", "octocat", key="ghp_SECRETTOKEN123")
    assert type(exc).__name__ == "SourceError" and "401" in str(exc)
    assert "ghp_SECRETTOKEN123" not in str(exc)


@respx.mock
@pytest.mark.parametrize(
    ("status", "headers"),
    [
        (403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "9999999999"}),
        (429, {"retry-after": "60"}),
        (403, {"retry-after": "30"}),
    ],
)
async def test_quota_exhausted(status: int, headers: dict[str, str]) -> None:
    respx.get(URL).mock(return_value=httpx.Response(status, headers=headers, json={}))
    exc = await failure(USER_TID, "rastro.Username", "octocat")
    assert isinstance(exc, QuotaExhausted) and exc.source == "people.github"
    assert exc.retry_after is not None and 1 <= exc.retry_after <= 86_400


@respx.mock
async def test_plain_403_is_an_error_not_a_quota() -> None:
    respx.get(URL).mock(return_value=httpx.Response(403, json={"message": "Forbidden"}))
    exc = await failure(USER_TID, "rastro.Username", "octocat")
    assert type(exc).__name__ == "SourceError" and "403" in str(exc)


@respx.mock
async def test_broken_and_unexpected_json_and_huge_body() -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, content=b"{no es json"))
    assert "JSON" in str(await failure(USER_TID, "rastro.Username", "octocat"))
    respx.get(URL).mock(return_value=httpx.Response(200, json=[1, 2]))
    assert "inesperada" in str(await failure(USER_TID, "rastro.Username", "octocat"))
    respx.get(URL).mock(
        return_value=httpx.Response(200, content=b'{"name":"' + b"a" * 2_000_000 + b'"}')
    )
    assert "grande" in str(await failure(USER_TID, "rastro.Username", "octocat"))


@respx.mock
async def test_network_failure_has_its_own_message() -> None:
    respx.get(URL).mock(side_effect=httpx.ConnectError("boom ghp_SECRETTOKEN123"))
    exc = await failure(USER_TID, "rastro.Username", "octocat", key="ghp_SECRETTOKEN123")
    assert "ConnectError" in str(exc) and "ghp_" not in str(exc)


@respx.mock
@pytest.mark.parametrize(
    "login",
    [
        "../x",
        "a/b",
        "%2e%2e",
        "..",
        "a b",
        "octo\ncat",
        "octo\r\ncat",
        "-octocat",
        "a" * 40,
        "oc.to",
        "",
        "octo%2fcat",
        "ñandú",
        "a?b=1",
    ],
)
async def test_hostile_login_never_reaches_the_network(login: str) -> None:
    route = respx.get(url__regex=r".*").mock(return_value=httpx.Response(200, json=PROFILE))
    exc = await failure(USER_TID, "rastro.Username", login)
    assert type(exc).__name__ == "SourceError" and "no es un usuario de GitHub" in str(exc)
    assert route.call_count == 0


@respx.mock
async def test_response_login_must_match_the_request() -> None:
    _mock({**PROFILE, "login": "otro"})
    exc = await failure(USER_TID, "rastro.Username", "octocat")
    assert type(exc).__name__ == "SourceError"


@respx.mock
async def test_limit_is_respected() -> None:
    _mock()
    out, _ = await run(USER_TID, "rastro.Username", "octocat", limit=3)
    assert len(out) == 3 and out[0].value == "octocat"
