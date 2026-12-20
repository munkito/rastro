"""Cadena Domain → IPv4 → AS con los transforms reales del paquete core y respuestas grabadas.

El cliente anti-SSRF se sustituye por uno de httpx que respx intercepta: aquí se prueba la cadena
completa (API, worker, aplicar, procedencia), no la red.
"""

from typing import Any

import httpx
import pytest
import respx

from rastro_api.main import app
from rastro_api.routers.common import master_key
from rastro_worker import execute
from tests.conftest import Client
from tests.graph_api_helpers import state
from tests.test_transforms_runs_api import graph_with, start


@pytest.fixture(autouse=True)
def plain_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(execute, "SafeClient", lambda **_: httpx.AsyncClient())


def ctx() -> dict[str, Any]:
    return {
        "redis": app.state.redis,
        "registry": app.state.transforms,
        "catalog": app.state.catalog,
        "master": master_key(),
        "allow": (),
    }


async def run_one(admin: Client, gid: str, tid: str, entity_id: str) -> dict[str, Any]:
    r = await start(admin, gid, tid, [entity_id])
    assert r.status_code == 202, r.text
    run = r.json()
    assert await execute.run_transform(ctx(), run["jobs"][0]["id"]) == "done"
    return run


@respx.mock
async def test_dominio_ip_as(admin: Client) -> None:
    respx.get("https://cloudflare-dns.com/dns-query").mock(
        return_value=httpx.Response(
            200, json={"Status": 0, "Answer": [{"type": 1, "data": "192.0.2.10"}]}
        )
    )
    respx.get("https://stat.ripe.net/data/network-info/data.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": "ok",
                "data_call_status": "supported",
                "data": {"asns": ["64496"], "prefix": "192.0.2.0/24"},
            },
        )
    )
    respx.get("https://stat.ripe.net/data/as-overview/data.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": "ok",
                "data_call_status": "supported",
                "data": {"holder": "EJEMPLO-AS"},
            },
        )
    )
    _, gid, [dom] = await graph_with(admin, ("rastro.Domain", "ejemplo.com"))
    await run_one(admin, gid, "core.dns.domain_to_ipv4", dom)
    st = await state(admin, gid)
    ip = next(e for e in st["entities"] if e["type_id"] == "rastro.IPv4Address")
    assert ip["value"] == "192.0.2.10"
    assert ip["provenance"][0]["transform_id"] == "core.dns.domain_to_ipv4"
    assert len(ip["provenance"][0]["raw_response_sha256"]) == 64
    await run_one(admin, gid, "core.ripestat.ip_to_as", ip["id"])
    st = await state(admin, gid)
    by_type = {e["type_id"]: e for e in st["entities"]}
    assert by_type["rastro.AS"]["value"] == "AS64496"
    assert by_type["rastro.AS"]["properties"]["name"] == "EJEMPLO-AS"
    assert by_type["rastro.Netblock"]["value"] == "192.0.2.0/24"
    links = {(lk["source_id"], lk["target_id"], lk["label"]) for lk in st["links"]}
    assert (dom, ip["id"], "A") in links
    assert (ip["id"], by_type["rastro.AS"]["id"], "anunciada por") in links
    assert all(not lk["manual"] for lk in st["links"])


async def test_telefono_enriquece_la_entrada_y_correo_da_su_dominio(admin: Client) -> None:
    """F6: transforms locales con el registro real; el teléfono se enriquece a sí mismo."""
    _, gid, [tel, mail] = await graph_with(
        admin,
        ("rastro.PhoneNumber", "+34 600 12 34 56"),
        ("rastro.EmailAddress", "ana@Sub.Example.COM"),
    )
    await run_one(admin, gid, "core.phone.parse", tel)
    await run_one(admin, gid, "core.email.to_domain", mail)
    st = await state(admin, gid)
    phone = next(e for e in st["entities"] if e["id"] == tel)
    assert phone["properties"]["line_type"] == "mobile"
    assert phone["properties"]["country_code"] == "ES"
    assert phone["provenance"][-1]["transform_id"] == "core.phone.parse"
    dom = next(e for e in st["entities"] if e["type_id"] == "rastro.Domain")
    assert dom["value"] == "sub.example.com"
    assert {(lk["source_id"], lk["label"]) for lk in st["links"]} == {(mail, "dominio")}
    assert len(st["entities"]) == 3
