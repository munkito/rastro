"""F6 sec, lote d: topes de paquete (F21), plazo de descarga (F41), token de servidor remoto
al cambiar la URL (F43) e IP del cliente tras el proxy (F52)."""

import asyncio
import copy
import ipaddress
import time
import uuid
from typing import Any

import httpx
import pytest
import respx
import yaml
from sqlalchemy import select
from starlette.requests import Request

from rastro_api.core.auth.deps import client_ip
from rastro_api.core.packages import fetch
from rastro_api.db.base import get_engine
from rastro_api.db.remote_models import RemoteServer
from rastro_api.settings import Settings, get_settings
from rastro_sdk.package_archive import MAX_TYPES, pack
from tests.conftest import Client
from tests.package_fixtures import files, upload, widget, zip_of
from tests.remote_fixtures import TOKEN, URL, create_server, mock_manifest

BASE = "/api/admin/remote-servers"


# --- F21 --------------------------------------------------------------------------------------


async def test_f6sec_f21_demasiados_tipos_422(admin: Client) -> None:
    entries = files()
    del entries["entities/tipos.yaml"]
    for k in range(0, MAX_TYPES + 1, 100):
        chunk = [widget("acme", f"T{i}") for i in range(k, min(MAX_TYPES + 1, k + 100))]
        entries[f"entities/f{k}.yaml"] = yaml.safe_dump(copy.deepcopy(chunk)).encode()
    r = await upload(admin, pack(entries))
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "package_too_many_types"


async def test_f6sec_f21_herencia_profunda_422(admin: Client) -> None:
    types = [widget("acme", "T0")]
    types += [widget("acme", f"T{i}", base=f"acme.T{i - 1}") for i in range(1, 20)]
    r = await upload(admin, zip_of(types=types))
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["detail"] == "package_invalid"
    assert any("profundidad" in p for p in body["problems"])


# --- F41 --------------------------------------------------------------------------------------


async def test_f6sec_f41_descarga_lenta_se_corta_por_plazo(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fetch, "FETCH_DEADLINE", 0.3)

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)  # cada lectura sería lenta pero «dentro» del plazo por lectura
        return httpx.Response(200, content=zip_of())

    t0 = time.monotonic()
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://lento.example/p.zip").mock(side_effect=slow)
        r = await admin.post(
            "/api/admin/packages/from-url",
            json={"url": "https://lento.example/p.zip", "allow_unsigned": True},
        )
    assert time.monotonic() - t0 < 3
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "download_failed"
    assert "plazo" in r.json()["info"]


# --- F43 --------------------------------------------------------------------------------------


async def stored_token(sid: str) -> str:
    async with get_engine().connect() as conn:
        row = await conn.scalar(
            select(RemoteServer.token_enc).where(RemoteServer.id == uuid.UUID(sid))
        )
    return row or ""


async def test_f6sec_f43_cambiar_la_url_borra_el_token(admin: Client) -> None:
    sid = (await create_server(admin))["id"]
    assert await stored_token(sid)
    r = await admin.patch(f"{BASE}/{sid}", json={"url": "https://atacante.example"})
    assert r.status_code == 200 and r.json()["has_token"] is False
    assert await stored_token(sid) == ""


async def test_f6sec_f43_cambiar_solo_el_host_borra_el_token(admin: Client) -> None:
    sid = (await create_server(admin))["id"]
    r = await admin.patch(f"{BASE}/{sid}", json={"url": "https://otro-host.example"})
    assert r.json()["has_token"] is False


async def test_f6sec_f43_url_nueva_con_token_nuevo_lo_guarda(admin: Client) -> None:
    sid = (await create_server(admin))["id"]
    before = await stored_token(sid)
    r = await admin.patch(
        f"{BASE}/{sid}", json={"url": "https://nuevo.example", "token": "OTRO-token-0123456789ab"}
    )
    assert r.json()["has_token"] is True
    assert await stored_token(sid) not in ("", before)


async def test_f6sec_f43_sin_cambio_de_url_se_conserva(admin: Client) -> None:
    sid = (await create_server(admin))["id"]
    before = await stored_token(sid)
    r = await admin.patch(f"{BASE}/{sid}", json={"url": URL, "enabled": False})
    assert r.json()["has_token"] is True and await stored_token(sid) == before


async def test_f6sec_f43_sin_token_no_se_envia_authorization(admin: Client) -> None:
    sid = (await create_server(admin))["id"]
    await admin.patch(f"{BASE}/{sid}", json={"url": "https://nuevo.example"})
    with respx.mock() as mock:
        route = mock_manifest(mock, url="https://nuevo.example")
        await admin.post(f"{BASE}/{sid}/test")
    assert route.called
    assert "authorization" not in route.calls.last.request.headers


async def test_f6sec_f43_la_auditoria_dice_que_se_borro_el_token(
    admin: Client, audit_log: Any
) -> None:
    sid = (await create_server(admin))["id"]
    await admin.patch(f"{BASE}/{sid}", json={"url": "https://nuevo.example"})
    rows = await audit_log(action="remote_server.updated")
    assert rows[0]["details"]["token_cleared"] is True
    assert TOKEN not in str(rows)


# --- F52 --------------------------------------------------------------------------------------


def req(peer: str | None, xff: str | None) -> Request:
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    scope: dict[str, Any] = {
        "type": "http",
        "headers": headers,
        "client": (peer, 5555) if peer else None,
    }
    return Request(scope)


@pytest.fixture
def proxied(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "trust_proxy", True)
    monkeypatch.setattr(s, "trusted_proxies_raw", "172.28.250.0/24")


def test_f6sec_f52_peer_de_confianza_usa_el_ultimo_salto(proxied: None) -> None:
    assert client_ip(req("172.28.250.2", "6.6.6.6, 203.0.113.9")) == "203.0.113.9"


def test_f6sec_f52_peer_ajeno_no_elige_su_ip(proxied: None) -> None:
    assert client_ip(req("172.30.0.5", "1.2.3.4")) == "172.30.0.5"


def test_f6sec_f52_sin_peer_conocido(proxied: None) -> None:
    assert client_ip(req(None, "1.2.3.4")) == "unknown"


def test_f6sec_f52_sin_trust_proxy_se_ignora_la_cabecera(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "trust_proxy", False)
    assert client_ip(req("172.28.250.2", "1.2.3.4")) == "172.28.250.2"


def test_f6sec_f52_por_defecto_los_rangos_privados_de_docker() -> None:
    nets = Settings.model_construct().trusted_proxies  # type: ignore[attr-defined]
    assert any(str(n) == "172.16.0.0/12" for n in nets)
    assert not any(ipaddress.ip_address("8.8.8.8") in n for n in nets)


def test_f6sec_f52_lista_mal_escrita_no_arranca() -> None:
    with pytest.raises(ValueError, match="RASTRO_TRUSTED_PROXIES"):
        Settings(
            DATABASE_URL="x", REDIS_URL="y", RASTRO_MASTER_KEY="z", RASTRO_TRUSTED_PROXIES="nope"
        )  # type: ignore[call-arg]
