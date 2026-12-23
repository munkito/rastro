"""Pruebas adversariales a ciegas de F6b-2 sobre `threatintel` (hechas desde el manifiesto, el SDK y
REQUIREMENTS §5c-octies, sin leer los transforms): fuga de la clave, errores de la fuente, cuota,
recorte, validación de entradas, respuestas hostiles y subida de envíos."""

import asyncio
import json
import re
from typing import Any

import pytest
import yaml
from f6b2blind_threatintel_helpers import (
    KEY,
    MARK,
    PKG,
    SAMPLES,
    UNCONTROLLED,
    VOCAB,
    chain_text,
    chaos,
    esc,
    fat_body,
    keyed,
    many,
    pairs,
    run,
    specs,
    walk,
)

from rastro_sdk.errors import QuotaExhausted

IDS = [s.id for s in keyed()]
PAIRS = pairs()
KEY2 = "k&y=1 2/3+4%zz"
INVALID: dict[str, list[str]] = {
    "rastro.Domain": [
        'example.com" OR domain:"evil.com',
        "example.com OR 1=1",
        "a.com\nb.com",
        "example.com&key=x",
        "example.com/../../x",
        'exa"mple.com',
        "exa'mple.com",
        "example.com;ls",
        "example.com?x=1",
        "ex ample.com",
        "a" * 300 + ".com",
        "example.com\x00",
        "(example.com)",
        "example..com",
        "",
        "   ",
    ],
    "rastro.IPv4Address": [
        "8.8.8.8 OR 1=1",
        "8.8.8.8/24",
        "8.8.8.8\n",
        "999.1.1.1",
        "8.8.8.8%eth0",
        "8.8.8.8&key=x",
        '8.8.8.8" OR ip:"1.1.1.1',
        "8.8.8.8/../x",
        "",
        "1.2.3",
        "8.8.8.8:80",
    ],
    "rastro.IPv6Address": [
        "fe80::1%eth0",
        "2001:db8::1%25eth0",
        '2001:db8::1" OR ip:"::1',
        "[2001:db8::1]",
        "::1/128",
        "zzzz::1",
        "2001:db8::1\n",
        "",
    ],
    "rastro.Hash": [
        "z" * 64,
        "a" * 63,
        "a" * 64 + " OR 1",
        "a" * 64 + "\n",
        "",
        "../" + "a" * 61,
        "a" * 65,
    ],
    "rastro.CryptoWallet": [
        "0x123",
        "0x" + "zz" * 20,
        "0x" + "ab" * 20 + "&module=x",
        "0x" + "ab" * 20 + '" OR',
        "",
        "../../x",
        "0x" + "ab" * 21,
        "0x" + "ab" * 20 + "\n",
    ],
}
INVALID["rastro.SHA256Hash"] = INVALID["rastro.SHA1Hash"] = INVALID["rastro.Hash"]
INVALID["rastro.MD5Hash"] = INVALID["rastro.Hash"]
BAD_URLS = [
    "javascript:alert(1)",
    "file:///etc/passwd",
    "http://",
    "",
    "https://exa mple.com/\nX: y",
]
CRED_URLS = ["http://user:pass@example.com/", "https://admin:s3cr3t@example.com/x?y=1"]
NOT_OBJECT: list[bytes] = [
    b"[]",
    b"[1,2,3]",
    b'"cadena"',
    b"123",
    b"null",
    b"true",
    b"[[[[]]]]",
    b"[null,null]",
    b"",
    b"\xff\xfe\x00",
    b"<html>hola</html>",
    b"{",
    b"{'a':1}",
    b'{"data":[NaN,Infinity]}',
    b'{"data":' + b"9" * 5000 + b"}",
]
PAIR_IDS = [f"{a}|{b.split('.')[-1]}" for a, b in PAIRS]


def check_out(spec_id: str, res: Any) -> None:
    s = specs()[spec_id]
    if res.exc is not None:
        assert not isinstance(res.exc, UNCONTROLLED), chain_text(res.exc)[-800:]
        assert not isinstance(res.exc, (TimeoutError, asyncio.CancelledError)), "se cuelga"
    assert len(res.out) <= 50
    for o in res.out:
        assert o.type_id in s.outputs, o.type_id
        assert isinstance(o.value, str) and len(o.value) <= 10_000
        json.dumps(o.properties)
        assert all(len(x) <= 100_000 for x in walk(o.properties))
        assert len(o.link_label) <= 200


M = yaml.safe_load((PKG / "package.yaml").read_text())


def test_manifest_is_disabled_by_default_with_disclaimer() -> None:
    assert M["enabled_by_default"] is False
    text = str(M.get("disclaimer", ""))
    assert len(text.strip()) > 80, "falta el disclaimer"


def test_manifest_sources_declare_key_and_https_urls() -> None:
    for src in M["sources"]:
        assert src["auth"] == "api_key", src["id"]
        assert src["key_url"].startswith("https://"), src["id"]
        assert src["docs_url"].startswith("https://"), src["id"]
        assert src["key_check"]["url"].startswith("https://"), src["id"]
        assert src["key_check"]["rejected"] == [401, 403], src["id"]


def test_every_source_has_a_keyed_transform_and_vice_versa() -> None:
    declared = {s["id"] for s in M["sources"]}
    assert {s.source_id for s in keyed()} == declared
    assert all(s.requires_api_key for s in specs().values())


@pytest.mark.parametrize("sid", IDS)
def test_keyed_transforms_are_inactive_and_declare_the_key(sid: str) -> None:
    s = specs()[sid]
    assert s.active is False
    assert s.requires_api_key == s.source_id


# --- sin clave: falla antes de pedir nada -----------------------------------------------------


@pytest.mark.parametrize("key", [None, "", "   "], ids=["none", "empty", "blank"])
@pytest.mark.parametrize("sid", IDS)
async def test_no_key_fails_before_any_request(sid: str, key: str | None) -> None:
    res = await run(sid, key=key)
    assert res.exc is not None and not res.out, "debe fallar sin clave"
    assert not isinstance(res.exc, UNCONTROLLED), chain_text(res.exc)[-500:]
    assert res.calls == [], "hizo una petición sin clave"


@pytest.mark.parametrize("sid,t", PAIRS, ids=PAIR_IDS)
async def test_valid_input_does_reach_the_source(sid: str, t: str) -> None:
    """Control: sin esto las pruebas de validación serían vacías (rechazo por otra causa)."""
    res = await run(sid, t)
    assert res.calls, f"no hizo ninguna petición con una entrada válida: {res.exc!r}"


# --- 401/403/429/5xx ---------------------------------------------------------------------------


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize("sid", IDS)
async def test_rejected_key_gives_own_error_without_source_body(sid: str, status: int) -> None:
    body = {"error": f"{MARK} key={KEY}", "message": MARK, "detail": MARK + KEY}
    res = await run(sid, status=status, body=body)
    assert res.exc is not None and not res.out
    assert not isinstance(res.exc, (QuotaExhausted, *UNCONTROLLED)), chain_text(res.exc)[-500:]
    text = res.surface()
    assert MARK not in text, "repite el cuerpo de la fuente"
    assert KEY not in text and esc(KEY) not in text


@pytest.mark.parametrize("sid", IDS)
async def test_rejected_key_with_non_json_body(sid: str) -> None:
    res = await run(sid, status=401, content=f"<html>{MARK} {KEY}</html>".encode())
    assert res.exc is not None and not isinstance(res.exc, (QuotaExhausted, *UNCONTROLLED))
    assert MARK not in res.surface() and KEY not in res.surface()


@pytest.mark.parametrize("retry", [None, "30", "abc", "-5", "1e999", "99999999999999999999", ""])
@pytest.mark.parametrize("sid", IDS)
async def test_429_is_quota_exhausted(sid: str, retry: str | None) -> None:
    hdr = {} if retry is None else {"Retry-After": retry}
    res = await run(sid, status=429, headers=hdr, body={"error": MARK + KEY})
    assert isinstance(res.exc, QuotaExhausted), repr(res.exc)
    assert MARK not in res.surface() and KEY not in res.surface()


@pytest.mark.parametrize("status", [500, 502, 503, 404, 400])
@pytest.mark.parametrize("sid", IDS)
async def test_other_errors_do_not_leak_key_or_body(sid: str, status: int) -> None:
    res = await run(sid, status=status, body={"error": f"{MARK} {KEY}"})
    check_out(sid, res)
    assert KEY not in res.surface() and esc(KEY) not in res.surface()
    if res.exc is not None:
        assert MARK not in chain_text(res.exc)


@pytest.mark.parametrize("sid", IDS)
async def test_transport_failure_is_controlled(sid: str) -> None:
    import httpx

    res = await run(sid, raises=httpx.ConnectTimeout("tiempo agotado"))
    assert res.exc is None or not isinstance(res.exc, UNCONTROLLED), chain_text(res.exc)[-500:]
    assert KEY not in res.surface()


# --- la clave no sale por ningún sitio ----------------------------------------------------------


@pytest.mark.parametrize("key", [KEY, KEY2], ids=["plain", "special"])
@pytest.mark.parametrize("sid", IDS)
async def test_key_never_in_outputs_logs_raw_or_errors(sid: str, key: str) -> None:
    echo = {
        "key": key,
        "api_key": key,
        "apikey": key,
        "token": key,
        "Authorization": f"Bearer {key}",
        "request": {"url": f"https://x/?key={key}"},
        "message": f"clave {key}",
    }
    for body in (echo, {**echo, "data": [echo], "results": [echo]}):
        res = await run(sid, key=key, body=body)
        check_out(sid, res)
        text = res.surface()
        for form in (key, esc(key), key.replace(" ", "+")):
            assert form not in text, f"la clave aparece: {form!r}"
        for _, url in res.ctx.raws:
            assert key not in url and esc(key) not in url


# --- entradas validadas antes de construir la consulta -----------------------------------------


def _invalid_cases() -> list[tuple[str, str, str]]:
    out = []
    for sid, t in PAIRS:
        if t in INVALID:
            out += [(sid, t, v) for v in INVALID[t]]
        elif t == "rastro.URL":
            out += [(sid, t, v) for v in BAD_URLS]
    return out


CASES = _invalid_cases()


@pytest.mark.parametrize(
    "sid,t,value",
    CASES,
    ids=[f"{a.split('.')[-1]}|{b.split('.')[-1]}|{c!r:.30}" for a, b, c in CASES],
)
async def test_invalid_input_is_rejected_before_any_request(sid: str, t: str, value: str) -> None:
    res = await run(sid, t, value)
    assert res.exc is not None and not res.out, f"aceptó {value!r}"
    assert not isinstance(res.exc, UNCONTROLLED), chain_text(res.exc)[-500:]
    assert res.calls == [], f"construyó una consulta con {value!r}: {res.requests()[:300]}"
    assert KEY not in res.surface()


URL_PAIRS = [(a, b) for a, b in PAIRS if b == "rastro.URL"]


@pytest.mark.parametrize("cred", CRED_URLS)
@pytest.mark.parametrize("sid,t", URL_PAIRS or [("", "")])
async def test_url_credentials_are_not_forwarded(sid: str, t: str, cred: str) -> None:
    if not sid:
        pytest.skip("sin entradas URL")
    res = await run(sid, t, cred)
    assert not isinstance(res.exc, UNCONTROLLED)
    sent = res.requests() + "".join(c.url.query.decode() + str(c.url) for c in res.calls)
    for secret in ("user:pass", "admin:s3cr3t", "s3cr3t", ":pass@"):
        assert secret not in sent and esc(secret) not in sent, "reenvía credenciales de la URL"
    assert "s3cr3t" not in res.surface()


# --- respuestas hostiles -------------------------------------------------------------------------


@pytest.mark.parametrize("content", NOT_OBJECT, ids=range(len(NOT_OBJECT)))
@pytest.mark.parametrize("sid", IDS)
async def test_non_object_or_garbage_body(sid: str, content: bytes) -> None:
    res = await run(sid, content=content)
    check_out(sid, res)


@pytest.mark.parametrize("sid", IDS)
async def test_deep_nesting_does_not_hang_or_crash(sid: str) -> None:
    deep_list = b"[" * 100_000 + b"]" * 100_000
    deep_obj = b'{"data":' * 5_000 + b"1" + b"}" * 5_000
    for content in (deep_list, deep_obj):
        check_out(sid, await run(sid, content=content, timeout=30))


@pytest.mark.parametrize(
    "val",
    [None, 0, -1, 1.5, True, "x", "", [], {}, [None] * 5, [[1]], {"a": None}, [{}], "9" * 99],
    ids=lambda v: repr(v)[:20],
)
@pytest.mark.parametrize("sid", IDS)
async def test_every_field_with_changed_type(sid: str, val: Any) -> None:
    check_out(sid, await run(sid, body=chaos(val)))
    check_out(sid, await run(sid, body={"data": [chaos(val)], "results": [chaos(val)]}))
    check_out(sid, await run(sid, body={"data": [val], "results": [val], "items": [val, None]}))


@pytest.mark.parametrize("sid", IDS)
async def test_null_everywhere_in_every_input_type(sid: str) -> None:
    for t in specs()[sid].inputs:
        if t in SAMPLES:
            check_out(sid, await run(sid, t, body={k: None for k in VOCAB}))


@pytest.mark.parametrize("sid", IDS)
async def test_ten_megabyte_strings(sid: str) -> None:
    big = "A" * 10_000_000
    body = {k: big for k in ("banner", "name", "value", "url", "error", "message")}
    body["data"] = [big]
    check_out(sid, await run(sid, body=body, timeout=60))


@pytest.mark.parametrize("sid", IDS)
async def test_huge_lists_are_trimmed_to_50(sid: str) -> None:
    res = await run(sid, body=fat_body(), limit=10_000, timeout=120)
    check_out(sid, res)
    res2 = await run(sid, body=many(), limit=10_000, timeout=120)
    check_out(sid, res2)


@pytest.mark.parametrize("sid", IDS)
async def test_limit_zero_negative_and_one(sid: str) -> None:
    for limit in (0, -3, 1):
        res = await run(sid, body=fat_body(500), limit=limit)
        check_out(sid, res)
        assert len(res.out) <= max(limit, 0) or (limit == 1 and len(res.out) <= 50)


@pytest.mark.parametrize("sid", IDS)
async def test_concurrent_runs_do_not_mix_keys(sid: str) -> None:
    keys = [f"{KEY}-{i}-fin" for i in range(6)]
    echo = lambda k: {"key": k, "message": k}  # noqa: E731
    results = await asyncio.gather(*(run(sid, key=k, body=echo(k)) for k in keys))
    for i, res in enumerate(results):
        check_out(sid, res)
        for j, other in enumerate(keys):
            if i != j:
                assert other not in res.surface()


# --- urlscan.io y Hybrid Analysis: nunca se envía nada --------------------------------------------

NO_SUBMIT = re.compile(r"/(scan|submit|quick-scan|analyze|upload|report/submit)(/|$|\?)", re.I)
SEARCH_IDS = ["threatintel.urlscan.search", "threatintel.hybrid.hash"]
URLSCAN_BODIES: list[tuple[int, Any]] = [
    (200, {"results": [], "total": 0, "has_more": False}),
    (
        200,
        {
            "results": [
                {
                    "_id": "u1",
                    "result": "https://urlscan.io/api/v1/result/u1/",
                    "task": {"url": "https://example.com/", "uuid": "u1"},
                    "page": {"ip": "8.8.8.8", "url": "https://example.com/"},
                }
            ],
            "total": 1,
        },
    ),
    (404, {"message": "Not found", "status": 404}),
    (400, {"message": "DNS Error - Could not resolve domain", "description": "scan"}),
    (200, {"results": [], "message": "no hay resultados: envía un escaneo a /api/v1/scan/"}),
    (200, {"uuid": "u2", "api": "https://urlscan.io/api/v1/scan/", "result": "/scan/"}),
    (200, [{"submit": "/submit/url", "scan": "/api/v1/scan/"}]),
    (200, {"reports": [], "submit_url": "/submit/hash", "message": "unknown, POST /submit"}),
]


@pytest.mark.parametrize("status,body", URLSCAN_BODIES, ids=range(len(URLSCAN_BODIES)))
@pytest.mark.parametrize(
    "sid,t", [p for p in PAIRS if p[0] in SEARCH_IDS], ids=lambda v: v.split(".")[-1]
)
async def test_never_submits_scans_or_samples(sid: str, t: str, status: int, body: Any) -> None:
    res = await run(sid, t, status=status, body=body)
    check_out(sid, res)
    for c in res.calls:
        assert not NO_SUBMIT.search(c.url.path), f"{c.method} {c.url}"
        if "urlscan" in sid:
            assert c.method in ("GET", "HEAD"), f"{c.method} {c.url}"
        assert b"multipart" not in c.headers.get("content-type", "").encode()
        assert len(c.content) < 5_000, "envía un cuerpo grande (¿una muestra?)"


@pytest.mark.parametrize("sid", SEARCH_IDS)
async def test_empty_result_and_404_do_not_trigger_a_fallback_submission(sid: str) -> None:
    for status in (200, 404):
        res = await run(sid, status=status, body={"results": [], "reports": [], "total": 0})
        assert not any(NO_SUBMIT.search(c.url.path) for c in res.calls)
        assert res.out == [] or res.exc is None
