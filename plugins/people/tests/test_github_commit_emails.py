"""GitHub, correos de commits: repos propios, filtros, topes, minimización y errores."""

import httpx
import respx
from people_tests_helpers import EMAILS_TID, GH, everything, failure, run

from rastro_sdk.errors import QuotaExhausted

REPOS = f"{GH}/users/octocat/repos"
LEAK = "mensaje secreto del commit"


def _repo(name: str, *, fork: bool = False, owner: str = "octocat") -> dict[str, object]:
    return {"name": name, "full_name": f"{owner}/{name}", "fork": fork, "owner": {"login": owner}}


def _commit(
    email: str, *, login: str | None = "octocat", name: str = "Octo Cat"
) -> dict[str, object]:
    return {
        "sha": "abc",
        "author": {"login": login} if login else None,
        "commit": {"author": {"email": email, "name": name}, "message": LEAK},
    }


def _commits(repo: str) -> str:
    return f"{GH}/repos/octocat/{repo}/commits"


def _mock_repos(repos: list[dict[str, object]]) -> respx.Route:
    return respx.get(REPOS).mock(return_value=httpx.Response(200, json=repos))


@respx.mock
async def test_collects_distinct_lowercase_emails_with_their_repo() -> None:
    _mock_repos([_repo("uno"), _repo("dos")])
    respx.get(_commits("uno")).mock(
        return_value=httpx.Response(
            200, json=[_commit("Ana@Ejemplo.example"), _commit("ana@ejemplo.example")]
        )
    )
    respx.get(_commits("dos")).mock(
        return_value=httpx.Response(
            200, json=[_commit("ana@ejemplo.example"), _commit("otro@ejemplo.example")]
        )
    )
    out, ctx = await run(EMAILS_TID, "rastro.Username", "octocat")
    assert [(o.type_id, o.value, o.properties["seen_in"]) for o in out] == [
        ("rastro.EmailAddress", "ana@ejemplo.example", "octocat/uno"),
        ("rastro.EmailAddress", "otro@ejemplo.example", "octocat/dos"),
    ]
    assert all(o.link_label for o in out)
    blob = everything(out, ctx)
    assert LEAK not in blob and "Octo Cat" not in blob


@respx.mock
async def test_request_shape_filters_by_author_and_owner_repos() -> None:
    repos = _mock_repos([_repo("uno")])
    commits = respx.get(_commits("uno")).mock(return_value=httpx.Response(200, json=[]))
    await run(EMAILS_TID, "rastro.Username", "octocat")
    q = repos.calls.last.request.url.params
    assert q["type"] == "owner" and q["sort"] == "pushed" and "per_page" in q
    assert commits.calls.last.request.url.params["author"] == "octocat"
    assert "per_page" in commits.calls.last.request.url.params


@respx.mock
async def test_forks_are_skipped_and_only_five_repos_are_read() -> None:
    names = [f"r{i}" for i in range(8)]
    _mock_repos([_repo("fork1", fork=True)] + [_repo(n) for n in names])
    routes = {
        n: respx.get(_commits(n)).mock(
            return_value=httpx.Response(200, json=[_commit(f"{n}@e.example")])
        )
        for n in names
    }
    fork = respx.get(_commits("fork1")).mock(return_value=httpx.Response(200, json=[]))
    out, _ = await run(EMAILS_TID, "rastro.Username", "octocat", limit=50)
    assert fork.call_count == 0
    assert [r for r, route in routes.items() if route.call_count] == names[:5]
    assert len(out) == 5


@respx.mock
async def test_repos_of_other_owners_are_ignored() -> None:
    _mock_repos([_repo("ajeno", owner="otra"), _repo("mio")])
    respx.get(_commits("mio")).mock(return_value=httpx.Response(200, json=[_commit("a@e.example")]))
    out, _ = await run(EMAILS_TID, "rastro.Username", "octocat")
    assert [o.properties["seen_in"] for o in out] == ["octocat/mio"]


@respx.mock
async def test_noreply_invalid_and_foreign_authors_are_dropped() -> None:
    _mock_repos([_repo("uno")])
    commits = [
        _commit("583231+octocat@users.noreply.github.com"),
        _commit("Octocat@USERS.NOREPLY.GITHUB.COM"),
        _commit("sin-arroba"),
        _commit("a b@e.example"),
        _commit("a@@e.example"),
        _commit("a@e.example\nb@e.example"),
        _commit(""),
        _commit("ajeno@e.example", login="otra"),
        _commit("sinlogin@e.example", login=None),
        _commit("bueno@e.example"),
        {"commit": "roto"},
        {"commit": {"author": None}},
        "x",
    ]
    respx.get(_commits("uno")).mock(return_value=httpx.Response(200, json=commits))
    out, _ = await run(EMAILS_TID, "rastro.Username", "octocat")
    assert [o.value for o in out] == ["sinlogin@e.example", "bueno@e.example"]


@respx.mock
async def test_at_most_twenty_emails_and_ctx_limit() -> None:
    _mock_repos([_repo("uno")])
    many = [_commit(f"u{i}@e.example") for i in range(40)]
    respx.get(_commits("uno")).mock(return_value=httpx.Response(200, json=many))
    out, _ = await run(EMAILS_TID, "rastro.Username", "octocat", limit=100)
    assert len(out) == 20
    out, _ = await run(EMAILS_TID, "rastro.Username", "octocat", limit=4)
    assert len(out) == 4


@respx.mock
async def test_empty_repo_409_and_missing_repo_404_are_skipped() -> None:
    _mock_repos([_repo("vacio"), _repo("borrado"), _repo("ok")])
    respx.get(_commits("vacio")).mock(return_value=httpx.Response(409, json={}))
    respx.get(_commits("borrado")).mock(return_value=httpx.Response(404, json={}))
    respx.get(_commits("ok")).mock(return_value=httpx.Response(200, json=[_commit("a@e.example")]))
    out, _ = await run(EMAILS_TID, "rastro.Username", "octocat")
    assert [o.value for o in out] == ["a@e.example"]


@respx.mock
async def test_hostile_repo_names_are_never_requested() -> None:
    bad = ["..", ".", "a/b", "x?y", "a b", "%2e%2e", "a\nb", ""]
    _mock_repos([_repo(n) for n in bad] + [_repo("bien")])
    respx.get(_commits("bien")).mock(
        return_value=httpx.Response(200, json=[_commit("a@e.example")])
    )
    out, _ = await run(EMAILS_TID, "rastro.Username", "octocat")
    assert [o.properties["seen_in"] for o in out] == ["octocat/bien"]
    assert all(
        "/octocat/bien/" in str(c.request.url)
        for c in respx.calls
        if "/repos/" in str(c.request.url)
    )


@respx.mock
async def test_user_not_found_gives_nothing() -> None:
    respx.get(REPOS).mock(return_value=httpx.Response(404, json={}))
    out, ctx = await run(EMAILS_TID, "rastro.Username", "octocat")
    assert out == [] and ctx.logs


@respx.mock
async def test_quota_in_a_commit_request_and_token_header() -> None:
    repos = _mock_repos([_repo("uno")])
    respx.get(_commits("uno")).mock(
        return_value=httpx.Response(403, headers={"x-ratelimit-remaining": "0"}, json={})
    )
    exc = await failure(EMAILS_TID, "rastro.Username", "octocat", key="ghp_SECRETTOKEN123")
    assert isinstance(exc, QuotaExhausted) and exc.source == "people.github"
    assert repos.calls.last.request.headers["authorization"] == "Bearer ghp_SECRETTOKEN123"


@respx.mock
async def test_broken_json_in_commits_is_a_clear_error() -> None:
    _mock_repos([_repo("uno")])
    respx.get(_commits("uno")).mock(return_value=httpx.Response(200, content=b"<html>"))
    assert "JSON" in str(await failure(EMAILS_TID, "rastro.Username", "octocat"))


@respx.mock
async def test_unexpected_shapes_and_hostile_login() -> None:
    respx.get(REPOS).mock(return_value=httpx.Response(200, json={"no": "lista"}))
    assert "inesperada" in str(await failure(EMAILS_TID, "rastro.Username", "octocat"))
    exc = await failure(EMAILS_TID, "rastro.Username", "../x")
    assert "no es un usuario de GitHub" in str(exc)
