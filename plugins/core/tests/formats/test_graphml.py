"""GraphML: exportar (legible por networkx) e importar el de Gephi y yEd."""

import io

import networkx as nx
import pytest
from fmt_helpers import FIXTURES, ent, exporter, graph_with, importer, sample_graph, src

from rastro_sdk.formats import ExportGraph
from rastro_sdk.safe_io import FormatError

W = exporter("core.graphml").write
P = importer("core.graphml").parse


def test_declaracion() -> None:
    assert exporter("core.graphml").extension == ".graphml"
    assert exporter("core.graphml").media_type == "application/graphml+xml"
    assert importer("core.graphml").extensions == (".graphml",)


def test_networkx_lee_nodos_enlaces_y_atributos() -> None:
    g = nx.read_graphml(io.BytesIO(W(sample_graph())))
    assert g.is_directed() and set(g.nodes) == {"e1", "e2", "e3"}
    n1 = g.nodes["e1"]
    assert (n1["type"], n1["value"], n1["label"]) == ("rastro.Domain", "Example.COM", "Example.COM")
    assert (n1["x"], n1["y"], n1["note"], n1["weight"], n1["bookmark"]) == (
        10.5,
        -3.0,
        "nota ñ €",
        4,
        "red",
    )
    assert n1["p:registrar"] == "ACME" and n1["p:tags"] == '["a", "b"]'
    n2 = g.nodes["e2"]
    assert n2["p:asn"] == 15133.0 and n2["p:cdn"] is False
    assert "x" not in n2 and "bookmark" not in n2 and "note" not in n2
    assert set(g.edges) == {("e1", "e2"), ("e2", "e3")}
    ed = g.edges["e1", "e2"]
    assert ed["label"] == "resuelve a" and ed["count"] == 3 and ed["p:ttl"] == 300.0


def test_enlace_huerfano_no_se_exporta() -> None:
    g = sample_graph()
    bad = {**g.links[0], "id": "l9", "target_id": "no"}
    g2 = ExportGraph(**{**g.__dict__, "links": [*g.links, bad]})
    assert len(nx.read_graphml(io.BytesIO(W(g2))).edges) == 2


def test_ida_y_vuelta_propia() -> None:
    parsed = P(src(W(sample_graph()), "x.graphml"))
    e1 = parsed.entities[0]
    assert (e1.type_id, e1.value, e1.x, e1.y, e1.note, e1.weight, e1.bookmark) == (
        "rastro.Domain",
        "Example.COM",
        10.5,
        -3.0,
        "nota ñ €",
        4,
        "red",
    )
    assert e1.properties == {"registrar": "ACME", "tags": ["a", "b"]}
    assert parsed.entities[1].properties == {"asn": 15133, "cdn": False}
    assert parsed.entities[1].x is None
    ln = parsed.links[0]
    assert (ln.source, ln.target, ln.label, ln.count, ln.properties) == (
        "e1",
        "e2",
        "resuelve a",
        3,
        {"ttl": 300},
    )


def test_gephi() -> None:
    parsed = P(src((FIXTURES / "gephi.graphml").read_bytes(), "g.graphml"))
    assert [(e.type_id, e.value) for e in parsed.entities] == [
        ("rastro.Phrase", "alfa.example"),
        ("rastro.Phrase", "beta.example"),
        ("rastro.Phrase", "n2"),
    ]
    a = parsed.entities[0]
    assert (a.x, a.y) == (12.5, -4.0)
    assert a.properties == {"score": 0.75, "active": True}
    assert (parsed.links[0].label, parsed.links[0].properties) == ("usa", {"weight": 2.5})
    assert parsed.links[0].direction == "none"
    assert len(parsed.links) == 2 and [s.row for s in parsed.skipped] == [3]


def test_yed() -> None:
    parsed = P(src((FIXTURES / "yed.graphml").read_bytes(), "y.graphml"))
    assert [e.value for e in parsed.entities] == ["mail.example.org", "10.0.0.1", "n2"]
    a = parsed.entities[0]
    assert (a.x, a.y, a.type_id) == (100.5, 200.0, "rastro.Phrase")
    assert a.properties == {"description": "servidor principal"}
    assert parsed.links[0].label == "resuelve a" and parsed.links[0].direction == "forward"


def test_dtd_es_error_de_formato() -> None:
    evil = b'<?xml version="1.0"?><!DOCTYPE g [<!ENTITY x SYSTEM "file:///etc/passwd">]><graphml/>'
    with pytest.raises(FormatError) as exc:
        P(src(evil, "x.graphml"))
    assert exc.value.code == "xml_forbidden"


def test_xml_roto_y_raiz_incorrecta() -> None:
    with pytest.raises(FormatError):
        P(src(b"<graphml>", "x.graphml"))
    with pytest.raises(FormatError) as exc:
        P(src(b"<otra/>", "x.graphml"))
    assert exc.value.code == "not_graphml"


def test_tabulador_y_retorno_iniciales_vuelven_exactos() -> None:
    from rastro_sdk.safe_io import parse_xml

    vals = ["\tTAB", "\rCR", "a\r\nb", " espacio "]
    g = graph_with([ent(f"e{i}", v, note=v) for i, v in enumerate(vals)])
    raw = W(g)
    parse_xml(raw)
    parsed = P(src(raw, "x.graphml"))
    assert [e.value for e in parsed.entities] == vals
    assert [e.note for e in parsed.entities] == vals
