"""Servidores TRX para las pruebas de F6 · E4: alta, lista de transforms y respuestas XML."""

import copy
from typing import Any

from tests.conftest import Client

TRX_URL = "https://trx.example"
TRX_TOKEN = "TOKEN-TRX-secreto-0123456789abcdef"
BASE = "/api/admin/remote-servers"

INVERTIR: dict[str, Any] = {
    "id": "invertir",
    "trx_name": "DominioAFraseInvertida",
    "display_name": "Dominio al revés",
    "input": ["rastro.Domain"],
    "outputs": ["rastro.Phrase"],
    "active": False,
    "personal_data": False,
    "settings": {"fallar": {"type": "bool", "default": False}},
}
CORREOS: dict[str, Any] = {
    "id": "correos",
    "trx_name": "DomainToEmail",
    "input": ["rastro.Domain"],
    "outputs": ["rastro.EmailAddress", "rastro.Phrase"],
    "active": True,
    "personal_data": True,
    "timeout": 20,
}


def items(*transforms: dict[str, Any]) -> list[dict[str, Any]]:
    return [copy.deepcopy(t) for t in (transforms or (INVERTIR, CORREOS))]


async def create_trx(
    admin: Client, name: str = "trx", *, url: str = TRX_URL, token: str | None = None
) -> dict[str, Any]:
    body: dict[str, Any] = {"name": name, "kind": "trx", "url": url}
    if token is not None:
        body["token"] = token
    r = await admin.post(BASE, json=body)
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def trx_with_transforms(
    admin: Client,
    name: str = "trx",
    *,
    url: str = TRX_URL,
    token: str | None = None,
    transforms: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    server = await create_trx(admin, name, url=url, token=token)
    r = await admin.put(
        f"{BASE}/{server['id']}/transforms", json={"transforms": transforms or items()}
    )
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def entity_xml(kind: str, value: str, fields: str = "") -> str:
    return (
        f'<Entity Type="{kind}"><Value>{value}</Value><Weight>100</Weight>'
        f"<AdditionalFields>{fields}</AdditionalFields>"
        '<DisplayInformation><Label Name="x" Type="text/html">ignorado</Label>'
        "</DisplayInformation></Entity>"
    )


def response_xml(entities: str = "", messages: str = "") -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?><MaltegoMessage>'
        f"<MaltegoTransformResponseMessage><Entities>{entities}</Entities>"
        f"<UIMessages>{messages}</UIMessages></MaltegoTransformResponseMessage></MaltegoMessage>"
    ).encode()


def ui(kind: str, text: str) -> str:
    return f'<UIMessage MessageType="{kind}">{text}</UIMessage>'
