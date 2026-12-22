"""Ayudas de las pruebas adversariales de `registries` (sin red: respx)."""

import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import respx

from rastro_sdk import InEntity, TransformSpec
from rastro_sdk.loader import Package, load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG_DIR = Path(__file__).resolve().parents[1]
PKG: Package = load_manifest(PKG_DIR)
SPECS: dict[str, TransformSpec] = {s.id: s for s in load_transforms(PKG)}

Responder = Callable[[httpx.Request], httpx.Response]


async def run_transform(
    tid: str,
    value: str,
    responder: Responder | None = None,
    *,
    type_id: str | None = None,
    ctx: FakeContext | None = None,
    **settings: Any,
) -> tuple[list[Any], FakeContext, list[httpx.Request]]:
    """Ejecuta el transform con respx. Devuelve (salida, contexto, peticiones hechas)."""
    s = SPECS[tid]
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if responder is not None:
            return responder(request)
        return httpx.Response(200, json={})

    with respx.mock(assert_all_called=False) as mock:
        mock.route().mock(side_effect=handler)
        async with httpx.AsyncClient() as http:
            use = ctx or FakeContext()
            use.http = http
            use.settings = {**s.settings_defaults(), **settings}
            out = await s.func(InEntity(type_id or s.inputs[0], value, {}, "e1"), use)
    return list(out), use, seen


# ---- análisis del SPARQL enviado -------------------------------------------------------------

_LIT = re.compile(r'"(?:[^"\\\n\r]|\\.)*"(?:@[A-Za-z][A-Za-z0-9-]*)?')


def sparql_of(request: httpx.Request) -> str:
    """La consulta SPARQL de una petición (GET con `query` o POST de formulario)."""
    q = request.url.params.get("query")
    if q is None and request.content:
        form = httpx.QueryParams(request.content.decode())
        q = form.get("query")
    assert q is not None, f"la petición no lleva consulta: {request.url}"
    return q


def java_unicode_unescape(text: str) -> str:
    """WDQS (Java) resuelve `\\uXXXX` si la barra va tras un número par de barras."""
    out: list[str] = []
    i = 0
    while i < len(text):
        if text[i] == "\\":
            run = 0
            while i + run < len(text) and text[i + run] == "\\":
                run += 1
            # las barras en pareja son literales; la última, sola, puede abrir \uXXXX
            out.append("\\" * (run - (run % 2)))
            i += run - (run % 2)
            if run % 2:
                m = re.match(r"\\u+([0-9A-Fa-f]{4})", text[i:])
                if m:
                    out.append(chr(int(m.group(1), 16)))
                    i += m.end()
                else:
                    out.append("\\")
                    i += 1
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


_ESC = {"t": "\t", "n": "\n", "r": "\r", "b": "\b", "f": "\f", '"': '"', "'": "'", "\\": "\\"}


def decode_literal(lit: str) -> str:
    body = re.sub(r"@[A-Za-z][A-Za-z0-9-]*$", "", lit)[1:-1]
    return re.sub(r"\\(.)", lambda m: _ESC.get(m.group(1), "\\" + m.group(1)), body)


def skeleton(query: str) -> tuple[str, list[str]]:
    """(consulta con cada literal sustituido por LIT, valores decodificados de los literales)."""
    pre = java_unicode_unescape(query)
    values: list[str] = []

    def sub(m: re.Match[str]) -> str:
        values.append(decode_literal(m.group(0)))
        lang = re.search(r"@[A-Za-z][A-Za-z0-9-]*$", m.group(0))
        return "LIT" + (lang.group(0) if lang else "")

    return _LIT.sub(sub, pre), values


def squash(text: str) -> str:
    """Forma de comparación: sin controles, espacios colapsados."""
    kept = "".join(
        c if not unicodedata.category(c).startswith("C") or c.isspace() else "" for c in text
    )
    return " ".join(kept.split())


CRASHES = (
    KeyError,
    IndexError,
    TypeError,
    AttributeError,
    UnicodeError,
    RecursionError,
    ZeroDivisionError,
    AssertionError,
)


async def run_or_reject(
    tid: str, value: str, responder: Responder | None = None, **kw: Any
) -> tuple[list[Any], list[httpx.Request], Exception | None]:
    """Como `run_transform`, pero un rechazo controlado (error propio con mensaje) es válido;
    un fallo interno (KeyError, TypeError…) se propaga y la prueba falla."""
    seen: list[httpx.Request] = []

    def spy(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return responder(request) if responder else httpx.Response(200, json={})

    try:
        out, _, _ = await run_transform(tid, value, spy, **kw)
    except CRASHES:
        raise
    except Exception as exc:
        assert str(exc).strip(), "el rechazo debe llevar un mensaje"
        return [], seen, exc
    return out, seen, None
