"""Servidor GLEIF falso para las pruebas adversariales: un grafo LEI -> matriz directa / última."""

import re
from typing import Any

import httpx

ADDR = {
    "addressLines": ["Calle Falsa 1"],
    "city": "Madrid",
    "country": "ES",
    "postalCode": "28001",
}


def lei(n: int) -> str:
    return f"TEST{n:016d}"[:20].ljust(20, "0")


def record(
    code: str, name: str | None = None, direct: str | None = None, ultimate: str | None = None
) -> dict[str, Any]:
    base = "https://api.gleif.org/api/v1/lei-records"
    rel: dict[str, Any] = {}
    for kind, parent in (("direct-parent", direct), ("ultimate-parent", ultimate)):
        if parent is not None:
            rel[kind] = {
                "links": {
                    "relationship-record": f"{base}/{code}/{kind}-relationship-record",
                    "lei-record": f"{base}/{parent}",
                }
            }
    return {
        "type": "lei-records",
        "id": code,
        "attributes": {
            "lei": code,
            "entity": {
                "legalName": {"name": name or f"Entidad {code[-4:]}"},
                "status": "ACTIVE",
                "legalAddress": ADDR,
                "headquartersAddress": ADDR,
            },
            "registration": {"status": "ISSUED"},
        },
        "relationships": rel,
    }


class GleifWorld:
    """`direct[x]` / `ultimate[x]`: LEI de la matriz de x (o ausente: 404). `names`: nombre de x."""

    def __init__(
        self,
        first: str,
        direct: dict[str, str],
        ultimate: dict[str, str] | None = None,
        name: str = "Acme",
    ):
        self.first = first
        self.name = name
        self.direct = direct
        self.ultimate = ultimate if ultimate is not None else {}
        self.hits: list[str] = []

    def rec(self, code: str, name: str | None = None) -> dict[str, Any]:
        return record(code, name, self.direct.get(code), self.ultimate.get(code))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.hits.append(str(request.url))
        if request.url.params.keys() & {
            "filter[entity.legalName]",
            "filter[fulltext]",
            "filter[lei]",
        }:
            return httpx.Response(200, json={"data": [self.rec(self.first, self.name)]})
        m = re.search(r"/lei-records/([^/]+)/(direct|ultimate)-parent$", path)
        if m:
            table = self.direct if m.group(2) == "direct" else self.ultimate
            parent = table.get(m.group(1))
            if parent is None:
                return httpx.Response(404, json={"errors": [{"status": "404"}]})
            return httpx.Response(200, json={"data": self.rec(parent)})
        m = re.search(r"/lei-records/([^/]+)$", path)
        if m:
            return httpx.Response(200, json={"data": self.rec(m.group(1))})
        return httpx.Response(404, json={})
