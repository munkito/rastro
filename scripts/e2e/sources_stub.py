"""Fuentes simuladas para el E2E: respuestas fijas, sin salir a Internet.

Con `RASTRO_SOURCE_STUB` el worker pide toda fuente a este servidor con el host original como
primer tramo de la ruta (`/stat.ripe.net/data/...`). Responde como el DoH de Cloudflare y como la
Data API de RIPEstat, con valores de documentación (RFC 5737, RFC 5398). Lo demás, 404.
Uso: python -I sources_stub.py [puerto]  (dentro de la red de docker-compose.e2e.yml).
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

IP = "203.0.113.10"
ASN = "64500"
PREFIX = "203.0.113.0/24"
HOLDER = "EJEMPLO-E2E - Red de documentación"

DNS = {
    "A": (1, IP),
    "AAAA": (28, "2001:db8::10"),
    "MX": (15, "10 mx1.example.net."),
    "NS": (2, "ns1.example.net."),
    "TXT": (16, '"v=spf1 -all"'),
}

RIPESTAT = {
    "network-info": {"asns": [ASN], "prefix": PREFIX},
    "as-overview": {"holder": HOLDER, "resource": ASN},
    "announced-prefixes": {"prefixes": [{"prefix": PREFIX}]},
}


def answer(path: str, query: dict[str, list[str]]) -> tuple[int, object]:
    host, _, rest = path.lstrip("/").partition("/")
    if host == "cloudflare-dns.com" and rest == "dns-query":
        name = (query.get("name") or [""])[0]
        rtype = (query.get("type") or ["A"])[0].upper()
        if name.startswith("nx-"):
            return 200, {"Status": 3, "Answer": []}
        found = DNS.get(rtype)
        rows = [{"name": name, "type": found[0], "TTL": 300, "data": found[1]}] if found else []
        return 200, {"Status": 0, "Answer": rows}
    if host == "stat.ripe.net" and rest.startswith("data/") and rest.endswith("/data.json"):
        call = rest[len("data/") : -len("/data.json")]
        if call in RIPESTAT:
            return 200, {"status": "ok", "data_call_status": "supported", "data": RIPESTAT[call]}
    return 404, {"error": "no simulado", "path": path}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        url = urlparse(self.path)
        status, body = answer(url.path, parse_qs(url.query))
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
