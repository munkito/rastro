"""Escaneo de seguridad de F6b-3 (`CLAUDE-SECURITY-20261223-155230/`): F1 (IP elegida por un peer
de confianza) y F2 (comprobación de clave sin plazo total)."""

import asyncio
from typing import Any

import httpx
import pytest
import respx
from starlette.requests import Request

from rastro_api.core.auth import ratelimit
from rastro_api.core.auth.deps import client_ip
from rastro_api.core.secrets import key_check
from rastro_api.settings import get_settings
from tests.conftest import ADMIN

WRONG = "contraseña-incorrecta-1"


def _req(peer: str, fwd: str) -> Request:
    scope: dict[str, Any] = {
        "type": "http",
        "headers": [(b"x-forwarded-for", fwd.encode())],
        "client": (peer, 5555),
    }
    return Request(scope)


@pytest.fixture
def proxied(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "trust_proxy", True)
    monkeypatch.setattr(s, "trusted_proxies_raw", "172.28.250.0/24")


@pytest.mark.parametrize("fwd", ["no-es-una-ip", "1.2.3.4 OR 1=1", "x" * 200, "1.2.3.4%eth0"])
def test_f1_ultimo_salto_que_no_es_ip_no_se_usa(proxied: None, fwd: str) -> None:
    """F1: un X-Forwarded-For que no es una IP no llega a los límites ni a la auditoría."""
    assert client_ip(_req("172.28.250.2", f"6.6.6.6, {fwd}")) == "172.28.250.2"


def test_f1_ultimo_salto_ip_canonica(proxied: None) -> None:
    assert client_ip(_req("172.28.250.2", "2001:DB8::1")) == "2001:db8::1"


@pytest.fixture
def trust_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "trust_proxy", True)
    monkeypatch.setattr(get_settings(), "trusted_proxies_raw", "127.0.0.1/32")


async def test_f1_ip_nueva_en_cada_intento_no_evita_el_tope_por_usuario(trust_proxy: None) -> None:
    """F1: quien elige su IP de origen no reparte los intentos contra una cuenta sin fin."""
    from tests.test_security_login import attempt

    limit = get_settings().login_max_failures * ratelimit.USER_LIMIT_FACTOR
    codes = [
        await attempt(ADMIN[0], WRONG, f"198.51.{i // 250}.{i % 250 + 1}") for i in range(limit + 2)
    ]
    assert codes[:limit] == [401] * limit
    assert codes[-1] == 429
    # la contraseña buena desde otra IP también espera: el tope es de la cuenta
    assert await attempt(ADMIN[0], ADMIN[1], "203.0.113.200") == 429


async def test_f2_fuente_que_gotea_acaba_en_el_plazo_total(monkeypatch: pytest.MonkeyPatch) -> None:
    """F2: el plazo de TIMEOUT_S es por operación; el total corta una respuesta que gotea."""
    monkeypatch.setattr(key_check, "TOTAL_S", 1.5)

    started: list[bool] = []

    async def drip(request: httpx.Request) -> httpx.Response:
        started.append(True)
        await asyncio.sleep(30)
        return httpx.Response(200)

    async def public(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    check = key_check.parse_key_check(
        {"url": "https://api.hunter.io/v2/account", "auth": {"in": "header", "name": "X-Key"}}
    )
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.hunter.io/v2/account").mock(side_effect=drip)
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        assert await key_check.check_key(check, "k3y", resolver=public) == "unreachable"
    assert loop.time() - t0 < 6
    assert started  # la petición salió: es el plazo total el que la corta (respx no la anota)
