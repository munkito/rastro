"""F6b3-04 (a ciegas): intentar romper el `key_check` de MaxMind (`basic_pair`, HEAD)."""

import base64
from pathlib import Path

import httpx
import pytest
import respx

from rastro_api.core.secrets.key_check import KeyCheckError, check_key, parse_key_check
from rastro_sdk.loader import load_manifest

GEO = Path(__file__).resolve().parents[3] / "plugins" / "geo"
URL = "https://download.maxmind.com/geoip/databases/GeoLite2-ASN/download?suffix=tar.gz"
SECRET = "123456:LiCeNsE_key-abc"
RAW = {
    "method": "HEAD",
    "url": URL,
    "auth": {"in": "basic_pair"},
    "ok": [200, 302],
    "rejected": [401, 403],
    "cost": "none",
}


def manifest_check() -> dict:
    src = {s["id"]: s for s in load_manifest(GEO).manifest["sources"]}["maxmind"]
    return src["key_check"]


async def run(secret: str = SECRET, raw: dict | None = None, **kw) -> str:
    return await check_key(parse_key_check(raw or RAW), secret, **kw)


def test_manifiesto_es_el_esperado() -> None:
    """F6b3-04: el manifiesto de geo declara basic_pair + HEAD + 200/302."""
    kc = manifest_check()
    assert kc["method"] == "HEAD" and kc["auth"] == {"in": "basic_pair"}
    assert 302 in kc["ok"] and kc["url"].startswith("https://download.maxmind.com/")
    assert parse_key_check(kc).auth_in == "basic_pair"


@pytest.mark.parametrize(
    "bad",
    [
        ":x",
        "x:",
        ":",
        "sinseparador",
        "",
        "a b:c",
        "a:b c",
        " 1:k",
        "1:k ",
        "1:k\n",
        "1:\tk",
        "ñ:k",
        "1:ñ",
        "\uff11\uff12:k",
        "1:" + "k" * 10000,
        "1" * 10000 + ":k",
        "1:k\x00",
        "1:k\x7f",
        "1:k‮",
    ],
)
async def test_forma_invalida_no_sale(bad: str) -> None:
    """F6b3-04: la clave de MaxMind exige id:clave; si no, error y ninguna petición."""
    with respx.mock(assert_all_called=False) as mock:
        route = mock.route(host="download.maxmind.com").mock(return_value=httpx.Response(200))
        with pytest.raises(KeyCheckError) as exc:
            await run(bad)
        assert not route.called
    if len(bad) > 3 and bad.strip():
        assert bad not in str(exc.value)


async def test_tres_partes_se_acepta_con_clave_con_dos_puntos() -> None:
    """`a:b:c`: se parte por el primer ':'; la clave puede llevar ':' y viaja íntegra."""
    with respx.mock() as mock:
        route = mock.head(URL).mock(return_value=httpx.Response(302))
        assert await run("a:b:c") == "valid"
    sent = route.calls.last.request.headers["authorization"]
    assert base64.b64decode(sent.removeprefix("Basic ")) == b"a:b:c"


async def test_cabecera_basic_correcta_y_head() -> None:
    """F6b3-04: Authorization Basic base64(id:clave), método HEAD, sin cuerpo."""
    with respx.mock() as mock:
        route = mock.head(URL).mock(
            return_value=httpx.Response(302, headers={"Location": "https://r2.example/x"})
        )
        assert await run() == "valid"
    req = route.calls.last.request
    assert req.method == "HEAD"
    assert req.headers["authorization"] == "Basic " + base64.b64encode(SECRET.encode()).decode()
    assert not req.content
    assert req.url.query == b"suffix=tar.gz"  # la query del manifiesto se conserva
    assert SECRET not in str(req.url)


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example/steal",
        "http://download.maxmind.com/x",
        "http://127.0.0.1/x",
        "//evil.example/x",
        "/relativa",
    ],
)
async def test_redireccion_no_se_sigue(location: str) -> None:
    """ADR 0016/0017: la 302 vale como clave válida y no se sigue (otro host, http)."""
    with respx.mock(assert_all_called=False) as mock:
        first = mock.head(URL).mock(
            return_value=httpx.Response(302, headers={"Location": location})
        )
        other = mock.route().mock(return_value=httpx.Response(200))
        res = await run()
        assert res == "valid"
        assert first.call_count == 1
        assert (
            all(c.request.url.host == "download.maxmind.com" for c in other.calls)
            and other.call_count <= 1
        )


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (200, "valid"),
        (302, "valid"),
        (401, "rejected"),
        (403, "rejected"),
        (429, "quota"),
        (500, "unreachable"),
        (503, "unreachable"),
        (301, "unknown"),
        (303, "unknown"),
        (307, "unknown"),
        (404, "unknown"),
        (418, "unknown"),
    ],
)
async def test_clasificacion(status: int, expected: str) -> None:
    """F6b-2: cada código cae en su resultado; solo 200/302 son válidas."""
    with respx.mock() as mock:
        mock.head(URL).mock(return_value=httpx.Response(status))
        assert await run() == expected


@pytest.mark.parametrize(
    "ip", ["10.0.0.5", "127.0.0.1", "169.254.169.254", "192.168.1.1", "::1", "fd00::1"]
)
async def test_ip_interna_unreachable_sin_peticion(ip: str) -> None:
    """Anti-SSRF: si el host resuelve a una IP interna, unreachable sin conectar (sin respx)."""

    async def resolver(host: str, port: int) -> list[str]:
        return [ip]

    assert await run(resolver=resolver) == "unreachable"


async def test_resolver_varias_internas() -> None:
    """Varias IP internas: ninguna recibe la clave."""

    async def resolver(host: str, port: int) -> list[str]:
        return ["10.0.0.5", "127.0.0.1"]

    assert await run(resolver=resolver) == "unreachable"


@pytest.mark.parametrize(
    "url",
    [
        "http://download.maxmind.com/x",
        "https://127.0.0.1/x",
        "https://localhost/x",
        "ftp://download.maxmind.com/x",
    ],
)
def test_url_peligrosa_rechazada(url: str) -> None:
    """La URL del key_check solo puede ser https a un host público."""
    with pytest.raises(KeyCheckError):
        parse_key_check({**RAW, "url": url})


async def test_error_de_red_no_filtra_la_clave() -> None:
    """La clave nunca está en el resultado, y la red caída da unreachable."""
    with respx.mock() as mock:
        mock.head(URL).mock(side_effect=httpx.ConnectError(f"boom {SECRET}"))
        res = await run()
    assert res == "unreachable" and SECRET not in res
    with respx.mock() as mock:
        mock.head(URL).mock(side_effect=httpx.ReadTimeout(f"t {SECRET}"))
        assert await run() == "unreachable"


@pytest.mark.parametrize("bad", ["", ":", "x:", "\n"])
async def test_excepcion_sin_clave(bad: str) -> None:
    """La excepción no contiene la clave (str y repr)."""
    secret = "9999:SUPER-SECRET-TOKEN" + bad if bad == "\n" else bad
    with pytest.raises(KeyCheckError) as exc:
        await run(secret)
    assert "SUPER-SECRET-TOKEN" not in str(exc.value) + repr(exc.value)
    assert "SUPER-SECRET-TOKEN" not in repr(exc.value.__cause__)


async def test_resultado_es_solo_un_literal() -> None:
    """El resultado es uno de los cinco literales, nunca texto de la respuesta."""
    with respx.mock() as mock:
        mock.head(URL).mock(return_value=httpx.Response(200, text=f"eco {SECRET}"))
        res = await run()
    assert res in {"valid", "rejected", "quota", "unreachable", "unknown"}


async def test_cuerpo_enorme_en_head_no_rompe() -> None:
    """Un HEAD con cuerpo enorme (servidor hostil) no cuelga ni cambia el resultado."""
    with respx.mock() as mock:
        mock.head(URL).mock(return_value=httpx.Response(200, content=b"x" * 5_000_000))
        assert await run() in {"valid", "unreachable", "unknown"}
