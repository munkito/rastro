"""Consultas SPARQL de Wikidata. El nombre va siempre como literal escapado, nunca concatenado.

`literal()` produce un único token de cadena SPARQL válido para cualquier texto: escapa `\\`, `"`,
saltos de línea y tabuladores, y convierte el resto de controles y separadores raros en `\\uXXXX`.
Las plantillas solo reciben ese literal (con su etiqueta de idioma) en una posición fija.
"""

import re
from typing import Any

MAX_LITERAL = 200
_ESCAPES = {
    "\\": "\\\\",
    '"': '\\"',
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
    "\b": "\\b",
    "\f": "\\f",
}
_UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]")
_QID = re.compile(r"/(Q[1-9]\d{0,12})$")
LANGS = ("es", "en")

ORGANIZATION = """\
SELECT ?item ?itemLabel ?lei ?cik ?website ?parent ?parentLabel ?sub ?subLabel WHERE {{
  VALUES ?label {{ {labels} }}
  ?item rdfs:label ?label .
  ?item wdt:P31/wdt:P279* wd:Q43229 .
  OPTIONAL {{ ?item wdt:P1278 ?lei }}
  OPTIONAL {{ ?item wdt:P5531 ?cik }}
  OPTIONAL {{ ?item wdt:P856 ?website }}
  OPTIONAL {{ ?item wdt:P749 ?parent }}
  OPTIONAL {{ ?item wdt:P355 ?sub }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "es,en" }}
}} LIMIT 80
"""

PERSON = """\
SELECT ?item ?itemLabel ?viaf ?position ?positionLabel ?start ?end WHERE {{
  VALUES ?label {{ {labels} }}
  ?item rdfs:label ?label .
  ?item wdt:P31 wd:Q5 .
  OPTIONAL {{ ?item wdt:P214 ?viaf }}
  OPTIONAL {{
    ?item p:P39 ?statement .
    ?statement ps:P39 ?position .
    OPTIONAL {{ ?statement pq:P580 ?start }}
    OPTIONAL {{ ?statement pq:P582 ?end }}
  }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "es,en" }}
}} LIMIT 120
"""


def literal(text: str) -> str:
    """Cadena SPARQL entre comillas dobles para `text` (recortado a 200 caracteres)."""
    out = []
    for ch in text[:MAX_LITERAL]:
        if ch in _ESCAPES:
            out.append(_ESCAPES[ch])
        elif _UNSAFE.match(ch):
            out.append(f"\\u{ord(ch):04x}" if ord(ch) <= 0xFFFF else "")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _labels(name: str) -> str:
    lit = literal(name)
    return " ".join(f"{lit}@{lang}" for lang in LANGS)


def organization_query(name: str) -> str:
    return ORGANIZATION.format(labels=_labels(name))


def person_query(name: str) -> str:
    return PERSON.format(labels=_labels(name))


def bindings(body: Any) -> list[dict[str, str]]:
    """Filas `{variable: valor}` de una respuesta `application/sparql-results+json`."""
    rows = ((body or {}).get("results") or {}).get("bindings") if isinstance(body, dict) else None
    out = []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict):
            out.append(
                {
                    k: str(v["value"])
                    for k, v in row.items()
                    if isinstance(v, dict) and isinstance(v.get("value"), str)
                }
            )
    return out


def qid(uri: str) -> str:
    """`http://www.wikidata.org/entity/Q42` → `Q42` ("" si no es una entidad de Wikidata)."""
    m = (
        _QID.search(uri)
        if uri.startswith(("http://www.wikidata.org/entity/", "https://www.wikidata.org/entity/"))
        else None
    )
    return m.group(1) if m else ""


def day(value: str) -> str | None:
    """Fecha ISO de un `xsd:dateTime` de Wikidata (`2019-06-03T00:00:00Z`); None si no es válida."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})T[\d:]+Z", value or "")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None
