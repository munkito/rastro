"""Resolvedor DoH de pruebas: respuestas fijas, sin salir a Internet (CI de las pruebas adversariales).

Responde en formato `application/dns-json` como Cloudflare: cualquier nombre que empiece por `nx-` da
NXDOMAIN; el resto, un registro del tipo pedido con un valor de documentación (RFC 5737 / RFC 3849).
Uso: python doh_stub.py [puerto]  (escucha solo en 127.0.0.1).
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ANSWERS = {
    "A": (1, "203.0.113.10"),
    "AAAA": (28, "2001:db8::10"),
    "CNAME": (5, "alias.example.net."),
    "MX": (15, "10 mx1.example.net."),
    "NS": (2, "ns1.example.net."),
    "TXT": (16, '"v=spf1 -all"'),
    "SOA": (6, "ns1.example.net. hostmaster.example.net. 1 7200 3600 1209600 3600"),
    "PTR": (12, "host.example.net."),
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        q = parse_qs(urlparse(self.path).query)
        name = (q.get("name") or [""])[0]
        rtype = (q.get("type") or ["A"])[0].upper()
        if name.startswith("nx-"):
            body = {"Status": 3, "Answer": []}
        elif rtype in ANSWERS:
            code, data = ANSWERS[rtype]
            body = {"Status": 0, "Answer": [{"name": name, "type": code, "TTL": 300, "data": data}]}
        else:
            body = {"Status": 0, "Answer": []}
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/dns-json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_: object) -> None:  # sin ruido en la CI
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8053
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
