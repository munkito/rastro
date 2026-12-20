"""Servidor remoto simulado (respx) y altas de servidores para las pruebas de F6 · E3."""

import copy
from typing import Any

import httpx
import respx

from tests.conftest import Client

URL = "https://remoto.example"
TOKEN = "TOKEN-REMOTO-secreto-0123456789abcdef"

SALUDO: dict[str, Any] = {
    "id": "dominio_a_saludo",
    "display_name": "Saludo al dominio",
    "description": "Ejemplo: devuelve una frase con el dominio",
    "input": ["rastro.Domain"],
    "outputs": ["rastro.Phrase"],
    "version": "1.0.0",
    "active": False,
    "personal_data": False,
    "settings": {"prefijo": {"type": "string", "default": "Hola"}},
    "timeout": 30,
}
CORREOS: dict[str, Any] = {
    "id": "dominio_a_correos",
    "input": ["rastro.Domain"],
    "outputs": ["rastro.EmailAddress"],
    "version": "2.0.0",
    "active": True,
    "personal_data": True,
}


def manifest(*transforms: dict[str, Any], **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "protocol": "rastro-remote/1",
        "server": {"name": "ejemplo", "version": "1.0.0"},
        "transforms": [copy.deepcopy(t) for t in (transforms or (SALUDO, CORREOS))],
    }
    body.update(over)
    return body


def mock_manifest(mock: respx.MockRouter, body: Any = None, *, url: str = URL) -> respx.Route:
    resp = (
        body if isinstance(body, httpx.Response) else httpx.Response(200, json=body or manifest())
    )
    return mock.get(f"{url}/manifest").mock(return_value=resp)


async def create_server(
    admin: Client, name: str = "ejemplo", *, url: str = URL, token: str = TOKEN
) -> dict[str, Any]:
    r = await admin.post(
        "/api/admin/remote-servers",
        json={"name": name, "kind": "rastro", "url": url, "token": token},
    )
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def server_with_manifest(
    admin: Client, name: str = "ejemplo", body: Any = None, *, url: str = URL
) -> dict[str, Any]:
    server = await create_server(admin, name, url=url)
    with respx.mock() as mock:
        mock_manifest(mock, body, url=url)
        r = await admin.post(f"/api/admin/remote-servers/{server['id']}/manifest")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out
