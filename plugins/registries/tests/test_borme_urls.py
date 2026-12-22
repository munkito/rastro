"""`urls_for_day`: sumario del BOE (XML y JSON, grabado de la API real) → XML de la sección A."""
# ruff: noqa: E501 - líneas de datos grabados (texto del BORME, JSON) y azar con semilla

import json
from datetime import date

import pytest
from registries_tests_helpers import FIXTURES, dataset_module

U = dataset_module("borme_urls")
SUMARIO = (FIXTURES / "borme" / "sumario_20240102.xml").read_bytes()
NOT_FOUND = (
    b'<?xml version="1.0" encoding="utf-8"?>\n<response><status><code>404</code>'
    b"<text>La informaci\xc3\xb3n solicitada no existe</text></status><data/></response>"
)


async def run(body: bytes) -> tuple[list[str], list[str]]:
    asked: list[str] = []

    async def fetch(url: str) -> bytes:
        asked.append(url)
        return body

    return await U.urls_for_day(date(2024, 1, 2), fetch), asked


async def test_sumario_xml_solo_seccion_a() -> None:
    urls, asked = await run(SUMARIO)
    assert asked == ["https://www.boe.es/datosabiertos/api/borme/sumario/20240102"]
    assert urls == [
        "https://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-1-01",
        "https://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-1-28",
        "https://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-1-41",
        "https://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-1-46",
    ]
    assert not any("BORME-B" in u or "BORME-C" in u for u in urls)


async def test_sumario_json_equivale_al_xml() -> None:
    doc = {
        "status": {"code": "200", "text": "ok"},
        "data": {
            "sumario": {
                "diario": {
                    "seccion": [
                        {
                            "codigo": "A",
                            "item": {
                                "url_xml": "https://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-1-01"
                            },
                        },
                        {
                            "codigo": "C",
                            "item": [
                                {
                                    "url_xml": "https://www.boe.es/diario_borme/xml.php?id=BORME-C-2024-1-01"
                                }
                            ],
                        },
                    ]
                }
            }
        },
    }
    urls, _ = await run(json.dumps(doc).encode())
    assert urls == ["https://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-1-01"]


@pytest.mark.parametrize("body", [NOT_FOUND, b"", b"  \n"])
async def test_dia_sin_publicacion_es_lista_vacia(body: bytes) -> None:
    assert (await run(body))[0] == []


@pytest.mark.parametrize(
    "body",
    [
        b"<html><body>mantenimiento</body></html>",
        b"{",
        b"<response><status><code>400</code><text>No soportado ningun mime</text></status></response>",
        b"<response><status><code>500</code></status></response>",
        b'<!DOCTYPE x [<!ENTITY a "b">]><response><status><code>200</code></status></response>',
        b"\x00\x01\x02",
    ],
)
async def test_respuesta_que_no_es_un_sumario_es_error(body: bytes) -> None:
    with pytest.raises(U.SumarioError):
        await run(body)


async def test_url_ajenas_o_raras_se_descartan() -> None:
    xml = (
        b'<response><status><code>200</code></status><data><sumario><diario><seccion codigo="A">'
        b"<item><url_xml>http://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-1-01</url_xml></item>"
        b"<item><url_xml>https://evil.example/diario_borme/xml.php?id=BORME-A-2024-1-02</url_xml></item>"
        b"<item><url_xml>https://www.boe.es/otra/ruta?id=BORME-A-2024-1-03</url_xml></item>"
        b"<item><url_xml>https://www.boe.es/diario_borme/xml.php?id=../../etc</url_xml></item>"
        b"<item><url_xml>https://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-1-05&amp;x=1</url_xml></item>"
        b"<item><url_xml>https://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-1-06</url_xml></item>"
        b"<item><url_xml>https://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-1-06</url_xml></item>"
        b"<item/></seccion></diario></sumario></data></response>"
    )
    assert (await run(xml))[0] == ["https://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-1-06"]


async def test_tope_de_urls() -> None:
    items = "".join(
        f"<item><url_xml>https://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-{i}-01</url_xml></item>"
        for i in range(1, 151)
    )
    xml = (
        '<response><status><code>200</code></status><data><sumario><diario><seccion codigo="A">'
        f"{items}</seccion></diario></sumario></data></response>"
    )
    assert len((await run(xml.encode()))[0]) == U.MAX_URLS == 100


async def test_sumario_demasiado_grande_no_se_analiza() -> None:
    """Escaneo del 22/12/2026 (F16): un sumario real ocupa decenas de KiB; uno enorme se rechaza
    antes de `json.loads` o del XML (el núcleo, además, lo analiza en un hijo con límites)."""
    huge = b'{"status": {"code": "200"}, "x": [' + b"[]," * (U.MAX_SUMARIO // 3) + b"[]]}"
    with pytest.raises(U.SumarioError, match="grande"):
        await run(huge)
