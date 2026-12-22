"""Adversarial F6b1-22 (BORME): `urls_for_day` declarada en el manifiesto con sumarios hostiles."""

import asyncio
import json
import time
from datetime import date
from typing import Any

import pytest
from adv_borme_helpers import BASE, INTERNAL, URLS


def _sumario(items_a: list[Any], items_b: list[Any] | None = None) -> bytes:
    secciones: list[dict[str, Any]] = [{"codigo": "A", "item": items_a}]
    if items_b is not None:
        secciones.append({"codigo": "B", "item": items_b})
    body = {"status": {"code": "200"}, "data": {"sumario": {"diario": [{"seccion": secciones}]}}}
    return json.dumps(body).encode()


def _urls(payload: bytes | Exception) -> list[str]:
    fetched: list[str] = []

    async def fetch(url: str) -> bytes:
        fetched.append(url)
        if isinstance(payload, Exception):
            raise payload
        return payload

    out = asyncio.run(URLS(date(2024, 1, 2), fetch))
    assert all(u.startswith("https://www.boe.es/") for u in fetched)
    return list(out)


def test_urls_only_section_a_and_only_boe_https() -> None:
    """F6b1-22: solo sección A y solo `https://www.boe.es/` (nada de otros hosts ni esquemas)."""
    good = BASE + "BORME-A-2024-1-28"
    items = [
        {"url_xml": good},
        {"url_xml": "https://evil.example/diario_borme/xml.php?id=BORME-A-2024-1-01"},
        {"url_xml": "http://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-1-02"},
        {"url_xml": "file:///etc/passwd"},
        {"url_xml": "//evil.example/x"},
        {"url_xml": "https://www.boe.es.evil.example/x"},
        {"url_xml": "https://www.boe.es@evil.example/x"},
        {"url_xml": "https://user:pw@www.boe.es/x"},
    ]
    out = _urls(_sumario(items, [{"url_xml": BASE + "BORME-B-2024-1-28"}]))
    assert good in out
    assert all(u.startswith("https://www.boe.es/") and "@" not in u for u in out)
    assert not any("BORME-B" in u for u in out)


def test_urls_deduplicated() -> None:
    """F6b1-22: la misma URL repetida en el sumario se pide una vez."""
    u = BASE + "BORME-A-2024-1-28"
    out = _urls(_sumario([{"url_xml": u}] * 50))
    assert out.count(u) <= 1


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"no es json",
        b"null",
        b"[]",
        b'{"data": null}',
        b'{"data": {"sumario": null}}',
        b'{"data": {"sumario": {"diario": null}}}',
        b'{"data": {"sumario": {"diario": [null, 3, "x", {"seccion": "A"}]}}}',
        b'{"data": {"sumario": {"diario": [{"seccion": [{"codigo": "A", "item": null}]}]}}}',
        b'{"data":{"sumario":{"diario":[{"seccion":[{"codigo":"A","item":[null,1,{"url_xml":5}]}]}]}}}',
        b'{"data": {"sumario": {"diario": []}}}',
        b"\xff\xfe\x00",
    ],
)
def test_urls_malformed_sumario_gives_empty_or_clear_error(payload: bytes) -> None:
    """F6b1-22: sumario mal formado: lista vacía o error claro, nunca KeyError/TypeError."""
    try:
        out = _urls(payload)
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}: {exc}")
    except Exception as exc:
        assert str(exc).strip()
        return
    assert out == []


def test_urls_fetch_failure_is_not_swallowed_into_wrong_data() -> None:
    """F6b1-22: si `fetch` falla, o se propaga o se devuelve vacío; jamás URLs inventadas."""
    try:
        out = _urls(RuntimeError("404"))
    except RuntimeError:
        return
    assert out == []


def test_urls_many_items_are_bounded() -> None:
    """F6b1-22: un sumario con 100 000 ítems no cuelga ni devuelve URLs ajenas. Desde el escaneo
    del 22/12/2026 (F16), un sumario de más de 2 MiB (este ocupa unos 7) se rechaza entero con
    `SumarioError` antes de analizarlo: también cumple «acotado y sin URLs ajenas»."""
    items = [{"url_xml": f"{BASE}BORME-A-2024-1-{i}"} for i in range(100_000)]
    start = time.monotonic()
    try:
        out = _urls(_sumario(items))
    except ValueError:  # SumarioError
        out = []
    assert time.monotonic() - start < 30
    assert all(u.startswith(BASE) for u in out)
