"""F6: GLEIF acota lo que normaliza (nombres enormes y registros de más)."""

import time
from typing import Any

import httpx
import pytest
import respx
from registries_tests_helpers import run, spec, triples

from rastro_sdk.datasets import normalize_name

TID = "registries.gleif.organization"
API = "https://api.gleif.org/api/v1"
LEI = "549300URJH9VSI58CS32"


def rec(lei: str, name: str) -> dict[str, Any]:
    return {
        "type": "lei-records",
        "id": lei,
        "attributes": {
            "lei": lei,
            "entity": {"legalName": {"name": name}, "status": "ACTIVE", "category": "GENERAL"},
            "registration": {"status": "ISSUED"},
        },
        "relationships": {},
    }


@respx.mock
async def test_un_nombre_legal_enorme_se_salta_sin_normalizarlo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spec(TID)  # carga el paquete antes de parchear

    seen: list[int] = []

    def spy(text: str) -> str:
        seen.append(len(text))
        return normalize_name(text)

    monkeypatch.setitem(spec(TID).func.__globals__, "normalize_name", spy)
    huge = "ACME " * 2_000_000  # 10 MB
    extra = [rec(f"TEST{i:016d}00", "Acme SA") for i in range(500)]  # más allá de la página
    data = [rec("TEST000000000000HUGE"[:20], huge), rec(LEI, "Acme SA"), *extra]
    # Referencia de la misma ejecución (también calienta): la misma página sin el nombre enorme.
    small = [rec("TEST000000000000HUGE"[:20], "Acme SA"), *data[1:]]
    respx.get(f"{API}/lei-records").mock(return_value=httpx.Response(200, json={"data": small}))
    start = time.monotonic()
    await run(TID, "rastro.Company", "Acme SA")
    ref = time.monotonic() - start
    seen.clear()
    respx.get(f"{API}/lei-records").mock(return_value=httpx.Response(200, json={"data": data}))
    start = time.monotonic()
    out, _ = await run(TID, "rastro.Company", "Acme SA")
    assert time.monotonic() - start < 20 * ref + 0.5
    assert max(seen) <= 1024
    assert len(seen) <= 1 + 10 * 2  # el nombre pedido + a lo sumo una página por consulta
    assert triples(out)[0][1] == "Acme SA"
