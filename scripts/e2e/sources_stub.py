"""Fuentes simuladas para el E2E: respuestas fijas, sin salir a Internet.

Con `RASTRO_SOURCE_STUB` el worker pide toda fuente a este servidor con el host original como
primer tramo de la ruta (`/stat.ripe.net/data/...`). Responde como el DoH de Cloudflare, la Data
API de RIPEstat, crt.sh, Shodan InternetDB, RDAP (bootstrap de IANA y servidor), el NVD y
VirusTotal. Las respuestas están en `stub_data/*.json`, con valores de documentación (RFC 5737,
RFC 5398, RFC 3849) y dominios `*.example`. Lo demás, 404.
Uso: python -I sources_stub.py [puerto]  (dentro de la red de docker-compose.e2e.yml).
"""

import json
import sys
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

DATA = Path(__file__).resolve().parent / "stub_data"
Reply = tuple[int, object]
NOT_FOUND: Reply = (404, {"error": "no simulado"})


def _load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def _fill(node: Any, domain: str) -> Any:
    """Sustituye `{d}` por el dominio en todos los textos de la plantilla."""
    if isinstance(node, str):
        return node.replace("{d}", domain)
    if isinstance(node, list):
        return [_fill(x, domain) for x in node]
    if isinstance(node, dict):
        return {k: _fill(v, domain) for k, v in node.items()}
    return node


DNS, RIPESTAT, CRTSH = _load("dns"), _load("ripestat"), _load("crtsh")
INTERNETDB, RDAP, NVD, VT = _load("internetdb"), _load("rdap"), _load("nvd"), _load("virustotal")


def _dns(query: dict[str, list[str]]) -> Reply:
    name = (query.get("name") or [""])[0]
    rtype = (query.get("type") or ["A"])[0].upper()
    if name.startswith("nx-"):
        return 200, {"Status": 3, "Answer": []}
    found = DNS.get(rtype)
    rows = [{"name": name, "type": found[0], "TTL": 300, "data": found[1]}] if found else []
    return 200, {"Status": 0, "Answer": rows}


def _ripestat(rest: str) -> Reply:
    if rest.startswith("data/") and rest.endswith("/data.json"):
        call = rest[len("data/") : -len("/data.json")]
        if call in RIPESTAT:
            return 200, {"status": "ok", "data_call_status": "supported", "data": RIPESTAT[call]}
    return NOT_FOUND


def _crtsh(query: dict[str, list[str]]) -> Reply:
    domain = (query.get("q") or [""])[0].removeprefix("%.")
    skip_expired = (query.get("exclude") or [""])[0] == "expired"
    rows = [
        {"id": i, "name_value": _fill(r["name_value"], domain)}
        for i, r in enumerate(CRTSH["rows"], start=1)
        if not (skip_expired and r.get("expired"))
    ]
    return 200, rows


def _internetdb(rest: str) -> Reply:
    found = INTERNETDB["ips"].get(rest)
    return (200, found) if found else (404, {"detail": "No information available"})


def _rdap(host: str, rest: str) -> Reply:
    if host == "data.iana.org" and rest.startswith("rdap/") and rest.endswith(".json"):
        kind = rest[len("rdap/") : -len(".json")]
        if kind in RDAP["bootstrap"]:
            return 200, RDAP["bootstrap"][kind]
    kind, _, name = rest.partition("/")
    if host == RDAP["server"] and kind == "domain" and name.endswith(".example"):
        return 200, _fill(RDAP["domain"], name)
    if host == RDAP["server"] and kind == "ip" and name:
        return 200, RDAP["ip"]
    return NOT_FOUND


def _nvd(query: dict[str, list[str]]) -> Reply:
    found = NVD["cves"].get((query.get("cveId") or [""])[0].upper())
    return 200, {"vulnerabilities": [{"cve": found}] if found else []}


def _virustotal(rest: str, headers: Mapping[str, str]) -> Reply:
    if not headers.get("x-apikey"):
        return 401, {"error": {"code": "WrongCredentialsError"}}
    kind, _, key = rest.removeprefix("api/v3/").partition("/")
    found = VT.get(kind, {}).get(key)
    if found is None:
        return 404, {"error": {"code": "NotFoundError"}}
    return 200, {"data": {"id": key, "type": kind, "attributes": found}}


def answer(
    path: str, query: dict[str, list[str]], headers: Mapping[str, str] | None = None
) -> Reply:
    """Respuesta (estado, JSON) a `GET /<host>/<ruta>?<consulta>`."""
    host, _, rest = path.lstrip("/").partition("/")
    heads = {k.lower(): v for k, v in (headers or {}).items()}
    if host == "cloudflare-dns.com" and rest == "dns-query":
        return _dns(query)
    if host == "stat.ripe.net":
        return _ripestat(rest)
    if host == "crt.sh":
        return _crtsh(query)
    if host == "internetdb.shodan.io":
        return _internetdb(rest)
    if host in ("data.iana.org", RDAP["server"]):
        return _rdap(host, rest)
    if host == "services.nvd.nist.gov" and rest == "rest/json/cves/2.0":
        return _nvd(query)
    if host == "www.virustotal.com" and rest.startswith("api/v3/"):
        return _virustotal(rest, heads)
    return 404, {"error": "no simulado", "path": path}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        url = urlparse(self.path)
        status, body = answer(url.path, parse_qs(url.query), dict(self.headers.items()))
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_: object) -> None:
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()  # noqa: S104 (red aislada del E2E)
