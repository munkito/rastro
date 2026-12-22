"""Fuentes simuladas para el E2E: respuestas fijas, sin salir a Internet.

Con `RASTRO_SOURCE_STUB` el worker pide toda fuente a este servidor con el host original como
primer tramo de la ruta (`/stat.ripe.net/data/...`). Responde como el DoH de Cloudflare, la Data
API de RIPEstat, crt.sh, Shodan InternetDB, RDAP (bootstrap de IANA y servidor), el NVD y
VirusTotal y, desde F6b-1, las fuentes de los paquetes `infra`, `vulns`, `registries`, `sanctions`,
`crypto`, `geo` y `breaches`, además de las descargas de sus conjuntos de datos (lista de Tor, KEV,
tickers de la SEC, listas de sanciones, sumario y XML del BORME), que no son JSON. Las respuestas
están en `stub_data/*.json`, con valores de documentación (RFC 5737, RFC 5398, RFC 3849), dominios
`*.example` y nombres inventados. Lo demás, 404.
Uso: python -I sources_stub.py [puerto]  (dentro de la red de docker-compose.e2e.yml).
"""

import json
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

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
CYMRU, TYPO, TOR = _load("infra_cymru"), _load("infra_typosquat"), _load("infra_tor")
MNEMONIC, PEERINGDB = _load("infra_mnemonic"), _load("infra_peeringdb")
LEAKIX, GREYNOISE = _load("infra_leakix"), _load("infra_greynoise")
KEV, EPSS, OSV, HASHLOOKUP = (
    _load(n) for n in ("vulns_kev", "vulns_epss", "vulns_osv", "vulns_hashlookup")
)
GLEIF, SEC, BORME = _load("registries_gleif"), _load("registries_sec"), _load("registries_borme")
SANCTIONS, ESPLORA = _load("sanctions_lists"), _load("crypto_esplora")
NOMINATIM, XPOSED = _load("geo_nominatim"), _load("breaches_xposedornot")
QUOTA_NAME = "quota.example"  # mnemonic contesta 402: la línea «cuota agotada» del panel de salida


def _typo_candidate(name: str) -> bool:
    """Nombre que el transform de typosquatting podría probar para el dominio base (no el base)."""
    base = TYPO["base"]
    try:
        label = (
            name.encode("ascii").decode("idna").split(".")[0]
        )  # los homoglifos llegan en punycode
    except UnicodeError:
        label = name.split(".")[0]
    return name != base and SequenceMatcher(None, label, base.split(".")[0]).ratio() >= 0.6


def _dns(query: dict[str, list[str]]) -> Reply:
    name = (query.get("name") or [""])[0]
    rtype = (query.get("type") or ["A"])[0].upper()
    if name.startswith("nx-"):
        return 200, {"Status": 3, "Answer": []}
    if name.endswith(".cymru.com"):  # Team Cymru: TXT de «IP → AS» y «AS → nombre»
        txt = CYMRU["txt"].get(name) if rtype == "TXT" else None
        if txt is None:
            return 200, {"Status": 3, "Answer": []}
        return 200, {"Status": 0, "Answer": [{"name": name, "type": 16, "TTL": 300, "data": txt}]}
    if _typo_candidate(name):  # solo existen los registrados; no tienen NS
        ip = TYPO["registered"].get(name) if rtype == "A" else None
        rows = [{"name": name, "type": 1, "TTL": 300, "data": ip}] if ip else []
        return 200, {"Status": 0, "Answer": rows}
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


def _by_key(table: Mapping[str, Any], key: str, miss: object) -> Reply:
    found = table.get(key)
    return (200, found) if found is not None else (404, miss)


def _mnemonic(rest: str) -> Reply:
    query = unquote(rest.removeprefix("pdns/v3/"))
    if query == QUOTA_NAME:
        return 402, {"responseCode": 402, "metaData": {"millisUntilResourcesAvailable": 5000}}
    return _by_key(MNEMONIC["queries"], query, {"responseCode": 404, "count": 0, "data": []})


def _greynoise(ip: str) -> Reply:
    miss = {"ip": ip, "noise": False, "riot": False, "message": "IP not observed"}
    return _by_key(GREYNOISE["ips"], ip, miss)


def _hashlookup(rest: str) -> Reply:
    value = rest.partition("/")[2].partition("/")[2].lower()
    known = {
        str(v).lower() for k, v in HASHLOOKUP["found"].items() if k in ("MD5", "SHA-1", "SHA-256")
    }
    return (200, HASHLOOKUP["found"]) if value in known else (404, {"message": "Not found"})


def _osv(rest: str) -> Reply:
    key = {"CVE-2099-0001": "found", "CVE-2099-0003": "no_packages"}.get(
        rest.rpartition("/")[2].upper()
    )
    return (200, OSV[key]) if key else (404, {"code": 5, "message": "Bug not found."})


def _gleif(rest: str) -> Reply:
    records = GLEIF["lei-records"]["data"]
    tail = rest.removeprefix("api/v1/lei-records").lstrip("/")
    if not tail:
        return 200, GLEIF["lei-records"]
    found = [r for r in records if r["id"] == tail]
    return (200, {"data": found[0]}) if found else (404, {"errors": [{"status": "404"}]})


def _esplora(rest: str) -> Reply:
    addr, _, tail = rest.removeprefix("api/address/").partition("/")
    if addr != ESPLORA["address"] or tail not in ("", "txs"):
        return 404, "Invalid Bitcoin address"
    return 200, ESPLORA["txs"] if tail else ESPLORA["stats"]


def _sec(host: str, rest: str) -> Reply:
    if host == "www.sec.gov" and rest == "files/company_tickers.json":
        return 200, SEC["company_tickers"]
    return _by_key(SEC, rest, {"error": "no simulado"}) if host == "data.sec.gov" else NOT_FOUND


def _boe(rest: str) -> Reply:
    """Sumario del BORME de hoy (UTC) con un XML de provincia; los demás días, «no publicado»."""
    today = datetime.now(UTC).strftime("%Y%m%d")
    if rest.startswith("datosabiertos/api/borme/sumario/"):
        if rest.rpartition("/")[2] == today:
            return 200, BORME["sumario"].replace("{fecha}", today)
        return (
            404,
            "<response><status><code>404</code><text>No encontrado</text></status></response>",
        )
    if rest == "diario_borme/xml.php":
        return 200, BORME["xml"].replace("{fecha}", today)
    return NOT_FOUND


def _text_download(host: str, rest: str) -> Reply | None:
    """Descargas de los conjuntos: lista de Tor (texto), KEV (JSON) y listas de sanciones (XML)."""
    sanctions = {
        ("webgate.ec.europa.eu", "fsd/fsf/public/files/xmlFullSanctionsList_1_1/content"): "eu_fsf",
        (
            "sanctionslistservice.ofac.treasury.gov",
            "api/PublicationPreview/exports/SDN.XML",
        ): "ofac_sdn",
        (
            "sanctionslistservice.ofac.treasury.gov",
            "api/PublicationPreview/exports/CONSOLIDATED.XML",
        ): "ofac_cons",
        ("scsanctions.un.org", "resources/xml/en/consolidated.xml"): "un_sc",
    }
    if (host, rest) in sanctions:
        return 200, SANCTIONS[sanctions[(host, rest)]]
    if host == "check.torproject.org" and rest == "torbulkexitlist":
        return 200, "\n".join(TOR["exit_ips"]) + "\n"
    if (
        host == "www.cisa.gov"
        and rest == "sites/default/files/feeds/known_exploited_vulnerabilities.json"
    ):
        return 200, KEV
    return None


def _f6b1(host: str, rest: str, query: dict[str, list[str]]) -> Reply | None:
    """Fuentes de los paquetes de F6b-1 (`None`: este host no es de ninguna)."""
    if (reply := _text_download(host, rest)) is not None:
        return reply
    if host == "api.mnemonic.no" and rest.startswith("pdns/v3/"):
        return _mnemonic(rest)
    if host == "www.peeringdb.com" and rest == "api/net":
        return _by_key(PEERINGDB["nets"], (query.get("asn") or [""])[0], {"data": [], "meta": {}})
    if host == "leakix.net" and rest.startswith(("host/", "domain/")):
        kind, _, name = rest.partition("/")
        return _by_key(LEAKIX[f"{kind}s"], unquote(name), {"error": "not found"})
    if host == "api.greynoise.io" and rest.startswith("v3/community/"):
        return _greynoise(rest.rpartition("/")[2])
    if host == "api.first.org" and rest == "data/v1/epss":
        return 200, EPSS[
            "found" if (query.get("cve") or [""])[0].upper() == "CVE-2099-0001" else "empty"
        ]
    if host == "api.osv.dev" and rest.startswith("v1/vulns/"):
        return _osv(rest)
    if host == "hashlookup.circl.lu" and rest.startswith("lookup/"):
        return _hashlookup(rest)
    if host == "api.gleif.org" and rest.startswith("api/v1/lei-records"):
        return _gleif(rest)
    if host in ("www.sec.gov", "data.sec.gov"):
        return _sec(host, rest)
    if host == "www.boe.es":
        return _boe(rest)
    if host in ("mempool.space", "blockstream.info") and rest.startswith("api/address/"):
        return _esplora(rest)
    if host == "nominatim.openstreetmap.org" and rest in ("search", "reverse"):
        return 200, NOMINATIM[rest]
    if host == "api.xposedornot.com" and rest.startswith("v1/check-email/"):
        return _by_key(XPOSED["emails"], unquote(rest.rpartition("/")[2]), {"Error": "Not found"})
    return None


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
    if (reply := _f6b1(host, rest, query)) is not None:
        return reply
    return 404, {"error": "no simulado", "path": path}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        url = urlparse(self.path)
        status, body = answer(url.path, parse_qs(url.query), dict(self.headers.items()))
        raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        kind = "application/json"
        if isinstance(body, str):
            kind = "application/xml" if body.lstrip().startswith("<") else "text/plain"
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_: object) -> None:
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()  # noqa: S104 (red aislada del E2E)
