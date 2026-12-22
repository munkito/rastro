"""Soporte de las pruebas adversariales de F6b-1 (datos personales, atribución, User-Agent, cuotas).

Solo usa el contrato público: `docs/api/F6b-1.md`, `REQUIREMENTS.md` y las ayudas de las pruebas."""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
import respx

from rastro_api.settings import get_settings
from tests.conftest import Client
from tests.f6_e3_adv_support import run_job
from tests.graph_api_helpers import add, new_graph, post_ok, state
from tests.test_transforms_runs_api import start

CONTACT = "osint-adv@ejemplo.es"
SECRET = "S3cr3t-Plain-Pass!"
SECRET_HASH = "$2b$12$ADVHASHSECRETxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"

# transform → (tipo de entrada, valor, propiedades)
INPUTS: dict[str, tuple[str, str, dict[str, Any]]] = {
    "geo.nominatim.address_to_location": ("rastro.Address", "Calle Mayor 1, 28013 Madrid", {}),
    "geo.nominatim.location_to_address": (
        "rastro.Location",
        "40.4168, -3.7038",
        {"latitude": 40.4168, "longitude": -3.7038},
    ),
    "breaches.xposedornot.email": ("rastro.EmailAddress", "victima@ejemplo.es", {}),
    "registries.wikidata.person": ("rastro.Person", "Ana Pérez García", {}),
    "registries.wikidata.organization": ("rastro.Organization", "Acme Corporation", {}),
    "registries.sec.organization": ("rastro.Organization", "Acme Corporation", {}),
    "registries.borme.company": ("rastro.Company", "Acme Iberica SL", {}),
    "sanctions.lists.person": ("rastro.Person", "Ana Pérez García", {}),
    "infra.mnemonic.dns_history": ("rastro.DNSName", "www.ejemplo.com", {}),
    "infra.mnemonic.ip_history": ("rastro.IPv4Address", "93.184.216.34", {}),
    "infra.leakix.host": ("rastro.IPv4Address", "93.184.216.34", {}),
    "infra.leakix.domain": ("rastro.Domain", "ejemplo.com", {}),
    "infra.greynoise.ip": ("rastro.IPv4Address", "93.184.216.34", {}),
    "infra.peeringdb.as_network": ("rastro.AS", "AS15169", {}),
    "infra.cymru.ip_to_as": ("rastro.IPv4Address", "93.184.216.34", {}),
    "registries.gleif.organization": ("rastro.Organization", "Acme Corporation", {}),
    "vulns.epss.cve": ("rastro.CVE", "CVE-2021-44228", {}),
    "vulns.osv.cve": ("rastro.CVE", "CVE-2021-44228", {}),
    "vulns.hashlookup.hash": ("rastro.SHA1Hash", "3a" * 20, {}),
    "crypto.btc.address": ("rastro.CryptoWallet", "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa", {}),
}

PERSONAL = [
    "geo.nominatim.address_to_location",
    "geo.nominatim.location_to_address",
    "breaches.xposedornot.email",
    "registries.wikidata.person",
    "registries.borme.company",
    "sanctions.lists.person",
]
CONTACT_ONLY = [
    "geo.nominatim.address_to_location",
    "geo.nominatim.location_to_address",
    "registries.wikidata.person",
    "registries.wikidata.organization",
    "registries.sec.organization",
]


@dataclass
class Seen:
    """Peticiones salientes que vio respx y sus instantes."""

    requests: list[httpx.Request] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.requests)

    def blob(self) -> str:
        """URL, cabeceras y cuerpo de todas las peticiones, en un solo texto."""
        parts = []
        for r in self.requests:
            parts.append(str(r.url))
            parts.extend(f"{k}={v}" for k, v in r.headers.items())
            parts.append(r.content.decode("utf-8", "replace"))
        return "\n".join(parts)


Responder = Callable[[httpx.Request], httpx.Response]


def ok_json(body: Any, status: int = 200, **headers: str) -> Responder:
    return lambda _r: httpx.Response(status, json=body, headers=headers)


@contextmanager
def upstream(responder: Responder | None = None) -> Iterator[Seen]:
    """Todo `https` saliente cae en respx (nada sale a la red); registra cada petición."""
    seen = Seen()

    def handle(request: httpx.Request) -> httpx.Response:
        seen.requests.append(request)
        return (responder or ok_json({}))(request)

    with respx.mock(assert_all_called=False, assert_all_mocked=False) as mock:
        mock.route().mock(side_effect=handle)
        yield seen


def set_contact(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    monkeypatch.setattr(get_settings(), "contact_email_raw", value or "")


async def launch(
    client: Client, tid: str, *, accept: bool = True, gid: str | None = None, **kw: Any
) -> tuple[str, dict[str, Any]]:
    """Crea un grafo con la entrada del transform y lo lanza; devuelve (grafo, ejecución)."""
    type_id, value, props = INPUTS[tid]
    if gid is None:
        _, gid = await new_graph(client)
        extra = {"properties": props} if props else {}
        res = await post_ok(client, gid, 0, add(value, type_id=type_id, **extra))
        ids = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    else:
        ids = [e["id"] for e in (await state(client, gid))["entities"] if e["value"] == value]
    if accept:
        kw.setdefault("disclaimer_accepted", True)
    r = await start(client, gid, tid, ids, **kw)
    assert r.status_code == 202, r.text
    body: dict[str, Any] = r.json()
    return gid, body


async def execute(client: Client, run: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Corre el job en el worker y devuelve (estado del job, el job de GET /api/runs/{id})."""
    status = await run_job(run["jobs"][0]["id"])
    got = await client.get(f"/api/runs/{run['id']}")
    assert got.status_code == 200, got.text
    return str(status), got.json()["jobs"][0]


async def run_once(
    client: Client, tid: str, responder: Responder | None = None, **kw: Any
) -> tuple[str, dict[str, Any], dict[str, Any], Seen]:
    """Lanza y ejecuta un transform con las respuestas dadas; (grafo, job, estado, peticiones)."""
    gid, run = await launch(client, tid, **kw)
    with upstream(responder) as seen:
        _, job = await execute(client, run)
    return gid, job, await state(client, gid), seen


def dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
