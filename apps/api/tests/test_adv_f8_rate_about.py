"""Pruebas adversariales a ciegas de F8-05 (límite general de la API) y F8-08/09 (/api/about)."""

import asyncio
import re
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from rastro_api.settings import DEFAULT_SOURCE_URL, Settings, get_settings
from tests.conftest import Client, MakeClient, new_client

Limits = Callable[..., None]


@pytest.fixture
def limits(monkeypatch: pytest.MonkeyPatch) -> Limits:
    def _set(session: int = 0, ip: int = 0) -> None:
        monkeypatch.setenv("RASTRO_API_RATE_PER_MIN", str(session))
        monkeypatch.setenv("RASTRO_API_RATE_PER_IP_MIN", str(ip))
        get_settings.cache_clear()

    yield _set
    monkeypatch.undo()
    get_settings.cache_clear()


async def _hammer(c: Client, n: int, path: str = "/api/auth/me") -> list[httpx.Response]:
    return [await c.get(path) for _ in range(n)]


async def test_por_sesion_429_con_retry_after(admin: Client, limits: Limits) -> None:
    limits(session=5)
    rs = await _hammer(admin, 12)
    codes = [r.status_code for r in rs]
    assert 429 in codes, codes
    first = codes.index(429)
    assert first >= 4, codes  # no antes de agotar el cupo (el login ya gastó algo de otra sesión)
    r = next(r for r in rs if r.status_code == 429)
    assert r.json() == {"detail": "too_many_requests"}
    ra = r.headers.get("retry-after", "")
    assert re.fullmatch(r"\d+", ra) and 1 <= int(ra) <= 60, ra


async def test_el_cupo_es_por_sesion(admin: Client, make_user: MakeClient, limits: Limits) -> None:
    other = await make_user("otra", "analyst")
    limits(session=4)
    await _hammer(admin, 10)
    r = await other.get("/api/auth/me")
    assert r.status_code == 200, r.text  # otra sesión de la misma IP sigue viva


async def test_por_ip_une_sesiones(admin: Client, make_user: MakeClient, limits: Limits) -> None:
    other = await make_user("otra2", "analyst")
    limits(ip=6)
    codes = [r.status_code for r in await _hammer(admin, 4)]
    codes += [r.status_code for r in await _hammer(other, 6)]
    assert 429 in codes, codes


async def test_cero_lo_apaga(admin: Client, limits: Limits) -> None:
    limits(session=0, ip=0)
    assert {r.status_code for r in await _hammer(admin, 30)} == {200}


async def test_health_exento(admin: Client, anon: Client, limits: Limits) -> None:
    limits(session=2, ip=2)
    for c in (admin, anon):
        rs = await _hammer(c, 15, "/api/health")
        assert 429 not in {r.status_code for r in rs}
        assert rs[0].status_code == 200


async def test_health_no_gasta_cupo(admin: Client, anon: Client, limits: Limits) -> None:
    limits(session=3, ip=3)
    await _hammer(anon, 20, "/api/health")
    assert (await admin.get("/api/auth/me")).status_code == 200


async def test_fuera_de_api_no_cuenta(anon: Client, limits: Limits) -> None:
    limits(session=1, ip=1)
    for path in ("/metrics", "/nada", "/apix", "/docs", "/"):
        rs = await _hammer(anon, 6, path)
        assert 429 not in {r.status_code for r in rs}, path


async def test_prefijo_parecido_a_api(anon: Client, limits: Limits) -> None:
    limits(session=1, ip=1)
    rs = await _hammer(anon, 6, "/apis/x")
    assert 429 not in {r.status_code for r in rs}


async def test_anonimo_tambien_se_limita_por_ip(anon: Client, limits: Limits) -> None:
    limits(ip=4)
    codes = [r.status_code for r in await _hammer(anon, 10, "/api/about")]
    assert 429 in codes, codes


async def test_cookie_basura_no_da_cupo_nuevo(anon: Client, limits: Limits) -> None:
    limits(session=100, ip=5)
    codes = []
    for i in range(12):
        c = new_client()
        c.cookies.set("rastro_session", f"basura{i}")
        codes.append((await c.get("/api/about")).status_code)
        await c.aclose()
    assert 429 in codes, codes  # girar cookies no esquiva el límite por IP


async def test_429_tambien_en_post(admin: Client, limits: Limits) -> None:
    limits(session=3)
    codes = [(await admin.post("/api/auth/logout-nope")).status_code for _ in range(8)]
    assert 429 in codes, codes


async def test_retry_after_baja_con_el_tiempo(admin: Client, limits: Limits) -> None:
    limits(session=2)
    rs = await _hammer(admin, 6)
    r = next(r for r in rs if r.status_code == 429)
    first = int(r.headers["retry-after"])
    await asyncio.sleep(1.2)
    r2 = await admin.get("/api/auth/me")
    if r2.status_code == 429:
        assert int(r2.headers["retry-after"]) <= first


async def test_concurrencia_no_pasa_del_tope(admin: Client, limits: Limits) -> None:
    limits(session=10)
    rs = await asyncio.gather(*[admin.get("/api/auth/me") for _ in range(40)])
    ok = sum(r.status_code == 200 for r in rs)
    assert ok <= 10 + 2, ok  # contador atómico (INCR): como mucho el cupo (+ el login previo)
    assert any(r.status_code == 429 for r in rs)


async def test_redis_caido_deja_pasar(
    anon: Client, limits: Limits, monkeypatch: pytest.MonkeyPatch
) -> None:
    import redis.asyncio as aredis

    limits(session=1, ip=1)

    async def boom(*a: Any, **k: Any) -> Any:
        raise aredis.ConnectionError("caído")

    monkeypatch.setattr(aredis.Redis, "execute_command", boom)
    monkeypatch.setattr(aredis.client.Pipeline, "execute", boom)
    codes = [(await anon.get("/api/about")).status_code for _ in range(5)]
    assert set(codes) == {200}, codes


# ---------------------------------------------------------------------------- /api/about


async def test_about_sin_sesion_y_campos(anon: Client) -> None:
    r = await anon.get("/api/about")
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, dict)
    assert "source_url" in body and body["source_url"] == get_settings().source_url
    assert re.match(r"https?://", body["source_url"])
    assert "AGPL" in str(body.get("license", "AGPL")).upper() or "license" not in body


async def test_about_no_filtra_secretos(anon: Client) -> None:
    txt = (await anon.get("/api/about")).text.lower()
    for bad in ("master_key", "password", "database_url", "redis_url", "secret", "token"):
        assert bad not in txt, bad


async def test_about_solo_get(anon: Client) -> None:
    for m in ("post", "put", "delete", "patch"):
        r = await getattr(anon, m)("/api/about")
        assert r.status_code in (404, 405), (m, r.status_code)


async def test_about_con_cookie_basura_sigue_publico(anon: Client) -> None:
    anon.cookies.set("rastro_session", "x" * 5000)
    assert (await anon.get("/api/about")).status_code == 200


async def test_about_refleja_la_variable(anon: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RASTRO_SOURCE_URL", "https://git.example.org/me/rastro")
    get_settings.cache_clear()
    try:
        r = await anon.get("/api/about")
        assert r.json()["source_url"] == "https://git.example.org/me/rastro"
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def _build(url: str) -> Settings:
    return Settings(RASTRO_SOURCE_URL=url)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "JAVASCRIPT:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:x",
        "file:///etc/passwd",
        "ftp://example.com/x",
        "//example.com/x",
        "example.com/repo",
        "",
        " ",
        "https://",
        "https:///path",
        "http://exa mple.com",
        "https://example.com/a b",
        " https://example.com",
        "https://example.com\n",
        "https://example.com/\nSet-Cookie: x=1",
        "https://example.com/\r\n",
        "https://user:pw@example.com",
        "https://exa\u202emple.com",
        "https://example.com:notaport",
        "javascript://example.com/%0aalert(1)",
        "https://example.com/" + "a" * 100_000 + " x",
    ],
)
def test_source_url_invalida_se_rechaza(url: str) -> None:
    with pytest.raises(Exception):  # noqa: B017 - ValidationError de pydantic
        _build(url)


@pytest.mark.parametrize(
    "url", ["https://github.com/a/b", "http://localhost:3000/x", "https://example.com"]
)
def test_source_url_valida(url: str) -> None:
    assert _build(url).source_url == url


def test_source_url_por_defecto() -> None:
    assert DEFAULT_SOURCE_URL.startswith("https://")
    assert _build(DEFAULT_SOURCE_URL).source_url == DEFAULT_SOURCE_URL
