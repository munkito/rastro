# ruff: noqa: E501, ASYNC109  (pruebas a ciegas: datos hostiles a propósito)
"""Ayudas de las pruebas adversariales a ciegas de F6b-2 (paquete `geo`)."""

import asyncio
import traceback
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote_plus

import httpx

from rastro_sdk import InEntity, TransformSpec
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
KEY = "zK9q-SECRETKEY-7f3a1b2c9d"
MARK = "CUERPO-HOSTIL-MARCA-5521"
SHA256 = "a" * 64
SAMPLES: dict[str, str] = {
    "rastro.Domain": "example.com",
    "rastro.IPv4Address": "8.8.8.8",
    # Revisión (Claude, 23/12): 2001:db8::/32 es de documentación (no pública) e IPinfo la rechaza con
    # razón; para el control de «entrada válida» hace falta una IPv6 pública.
    "rastro.IPv6Address": "2606:4700:4700::1111",
    "rastro.URL": "https://example.com/a?b=1",
    "rastro.Hash": SHA256,
    "rastro.SHA256Hash": SHA256,
    "rastro.SHA1Hash": "b" * 40,
    "rastro.MD5Hash": "c" * 32,
    "rastro.CryptoWallet": "0x" + "ab" * 20,
    "rastro.Organization": "Acme Ltd",
    "rastro.Company": "00000006",
}
VOCAB = [
    "data",
    "results",
    "result",
    "matches",
    "items",
    "records",
    "hits",
    "assets",
    "hosts",
    "services",
    "ports",
    "port",
    "banner",
    "vulns",
    "vulnerabilities",
    "cves",
    "subdomains",
    "records",
    "domains",
    "hostnames",
    "tags",
    "pulse_info",
    "pulses",
    "passive_dns",
    "indicators",
    "ioc",
    "iocs",
    "urls",
    "url",
    "url_list",
    "malware",
    "malware_printable",
    "file_name",
    "sha256_hash",
    "md5_hash",
    "sha1_hash",
    "signature",
    "reporter",
    "query_status",
    "ip_str",
    "ip",
    "host",
    "domain",
    "hostname",
    "org",
    "isp",
    "asn",
    "country",
    "country_code",
    "product",
    "version",
    "protocol",
    "transport",
    "service",
    "certificate",
    "cert",
    "issuer",
    "subject",
    "page",
    "task",
    "stats",
    "verdicts",
    "total",
    "count",
    "next",
    "error",
    "message",
    "status",
    "type",
    "value",
    "name",
    "threats",
    "feeds",
    "attributes",
    "riskfactors",
    "risk",
    "properties",
    "http",
    "ssl",
    "tls",
    "dns",
    "a",
    "aaaa",
    "mx",
    "ns",
    "txt",
    "history",
    "values",
    "ips",
    "organizations",
    "first_seen",
    "last_seen",
    "id",
    "hash",
    "verdict",
    "threat_score",
    "av_detect",
    "vx_family",
    "tags",
    "classification_tags",
    "extracted_files",
    "issues",
    "current_dns",
    "open_port_no",
    "ip_info",
    "whois",
    "results_list",
    "address",
    "balance",
    "result",
    "transactions",
    "txs",
    "tx",
    "message",
    "company_number",
    "title",
    "company_name",
    "officers",
    "items",
    "etag",
    "kind",
    "loc",
    "city",
    "region",
    "postal",
]
UNCONTROLLED = (
    TypeError,
    AttributeError,
    KeyError,
    IndexError,
    RecursionError,
    MemoryError,
    ZeroDivisionError,
    UnicodeError,
    OverflowError,
    AssertionError,
    NameError,
)
_SPECS: dict[str, TransformSpec] = {}


def specs() -> dict[str, TransformSpec]:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS


def keyed() -> list[TransformSpec]:
    return [s for s in specs().values() if s.requires_api_key]


def pairs() -> list[tuple[str, str]]:
    return [(s.id, t) for s in keyed() for t in s.inputs if t in SAMPLES]


def first_input(s: TransformSpec) -> str:
    return next(t for t in s.inputs if t in SAMPLES)


def many(n: int = 5_000) -> list[dict[str, Any]]:
    """Elementos con valores distintos y los nombres de campo más comunes."""
    return [
        {
            "port": 1 + i % 65000,
            "ip_str": f"10.{i // 65536 % 256}.{i // 256 % 256}.{i % 256}",
            "ip": f"10.1.{i // 256 % 256}.{i % 256}",
            "host": f"h{i}.example.net",
            "hostname": f"h{i}.example.net",
            "domain": f"d{i}.example.org",
            "subdomain": f"s{i}",
            "url": f"http://e{i}.example.com/x",
            "value": f"v{i}",
            "indicator": f"i{i}",
            "ioc": f"ioc{i}",
            "sha256_hash": f"{i:064x}",
            "name": f"n{i}",
            "id": f"id{i}",
            "cve": f"CVE-2020-{i}",
            "product": f"p{i}",
            "service": "http",
            "protocol": "tcp",
            "transport": "tcp",
            "address": f"a{i}",
        }
        for i in range(n)
    ]


def fat_body(n: int = 5_000) -> dict[str, Any]:
    big = many(n)
    return {k: big for k in VOCAB if k not in ("port", "error", "message", "status")}


def chaos(v: Any) -> dict[str, Any]:
    return {k: v for k in VOCAB}


def walk(x: Any) -> list[str]:
    """Todas las cadenas de un valor (claves incluidas)."""
    if isinstance(x, str):
        return [x]
    if isinstance(x, dict):
        return [s for k, v in x.items() for s in [*walk(k), *walk(v)]]
    if isinstance(x, (list, tuple, set)):
        return [s for v in x for s in walk(v)]
    return [repr(x)]


def chain_text(exc: BaseException | None) -> str:
    if exc is None:
        return ""
    return "".join(traceback.format_exception(exc)) + repr(exc.args)


class Result:
    def __init__(self) -> None:
        self.out: list[Any] = []
        self.exc: BaseException | None = None
        self.ctx: FakeContext = FakeContext()
        self.calls: list[Any] = []

    def surface(self) -> str:
        """Todo lo observable: entidades, enlaces, propiedades, logs, raw y errores."""
        parts = [str(o.type_id) + str(o.value) + str(o.link_label) for o in self.out]
        parts += walk([o.properties for o in self.out])
        parts += [m for _, m in self.ctx.logs] + [u for _, u in self.ctx.raws]
        parts.append(chain_text(self.exc))
        return "\n".join(parts)

    def requests(self) -> str:
        return "\n".join(
            f"{c.method} {unquote_plus(str(c.url))} {unquote_plus(c.content.decode('latin-1'))}"
            for c in self.calls
        )


async def run(
    spec_id: str,
    type_id: str | None = None,
    value: str | None = None,
    *,
    key: str | None = KEY,
    body: Any = None,
    status: int = 200,
    headers: dict[str, str] | None = None,
    content: bytes | None = None,
    raises: Exception | None = None,
    limit: int = 12,
    settings: dict[str, Any] | None = None,
    props: dict[str, Any] | None = None,
    timeout: float = 60.0,
) -> Result:
    """Una ejecución con un cliente falso (MockTransport): sin red y sin estado global."""
    s = specs()[spec_id]
    t = type_id or first_input(s)
    v = SAMPLES[t] if value is None else value
    res = Result()

    async def handler(request: httpx.Request) -> httpx.Response:
        await request.aread()
        res.calls.append(request)
        if raises is not None:
            raise raises
        if content is not None:
            return httpx.Response(status, content=content, headers=headers)
        return httpx.Response(status, json={} if body is None else body, headers=headers)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        cfg = {**s.settings_defaults(), **(settings or {})}
        res.ctx = FakeContext(limit=limit, settings=cfg, api_key=key, http=http)
        try:
            res.out = list(
                await asyncio.wait_for(s.func(InEntity(t, v, props or {}, "e1"), res.ctx), timeout)
            )
        except Exception as exc:
            res.exc = exc
    return res


def esc(x: str) -> str:
    return quote(x, safe="")
