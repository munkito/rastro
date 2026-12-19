"""Auditoría F6: los importadores paran al pasar el tope mientras construyen, no después."""

import hashlib
import json

import pytest
from fmt_helpers import importer, make_zip, src

from rastro_sdk import formats
from rastro_sdk.safe_io import MAX_XML_ELEMENTS, FormatError, parse_xml


def test_graphml_de_muchos_nodos_vacios_se_corta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(formats, "MAX_PARSED_ENTITIES", 50)
    body = "".join(f'<node id="n{i}"/>' for i in range(60))
    xml = f'<graphml xmlns="http://graphml.graphdrawing.org/xmlns"><graph>{body}</graph></graphml>'
    with pytest.raises(FormatError) as exc:
        importer("core.graphml").parse(src(xml.encode(), "g.graphml"))
    assert exc.value.code == "too_many_items"


def test_graphml_de_muchos_enlaces_se_corta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(formats, "MAX_PARSED_LINKS", 5)
    body = "<node id='a'/>" + "".join("<edge source='a' target='a'/>" for _ in range(8))
    xml = f'<graphml xmlns="http://graphml.graphdrawing.org/xmlns"><graph>{body}</graph></graphml>'
    with pytest.raises(FormatError) as exc:
        importer("core.graphml").parse(src(xml.encode(), "g.graphml"))
    assert exc.value.code == "too_many_items"


def test_xml_con_millones_de_elementos_se_rechaza_antes_de_construir() -> None:
    data = b"<r>" + b"<n/>" * (MAX_XML_ELEMENTS + 1) + b"</r>"
    with pytest.raises(FormatError) as exc:
        parse_xml(data)
    assert exc.value.code == "xml_too_big"


def test_xml_utf16_tambien_cuenta() -> None:
    data = ("<r>" + "<n/>" * (MAX_XML_ELEMENTS + 1) + "</r>").encode("utf-16")
    with pytest.raises(FormatError) as exc:
        parse_xml(data)
    assert exc.value.code == "xml_too_big"


def _rastro(graph: dict[str, object]) -> bytes:
    body = json.dumps(graph).encode()
    manifest = {
        "format": "rastro",
        "version": 1,
        "files": {"graph.json": {"sha256": hashlib.sha256(body).hexdigest(), "size": len(body)}},
    }
    return make_zip({"graph.json": body, "manifest.json": json.dumps(manifest)})


def test_rastro_con_demasiadas_entidades_se_corta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(formats, "MAX_PARSED_ENTITIES", 3)
    ents = [{"id": f"e{i}", "type_id": "rastro.Phrase", "value": "v"} for i in range(5)]
    data = _rastro({"format": "rastro-graph", "version": 1, "entities": ents, "links": []})
    with pytest.raises(FormatError) as exc:
        importer("core.rastro").parse(src(data, "g.rastro"))
    assert exc.value.code == "too_many_items"
