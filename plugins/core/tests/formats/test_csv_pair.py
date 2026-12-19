"""CSV: exportar el par entities.csv y links.csv e importarlo de vuelta."""

import csv
import io
from typing import Any

import pytest
from fmt_helpers import exporter, importer, make_zip, read_zip, sample_graph, src

from rastro_sdk.formats import ExportGraph
from rastro_sdk.safe_io import FormatError

W = exporter("core.csv").write
P = importer("core.csv_pair").parse


def rows(raw: bytes, name: str) -> list[list[str]]:
    body = read_zip(raw)[name]
    assert body.startswith(b"\xef\xbb\xbf")
    return list(csv.reader(io.StringIO(body.decode("utf-8-sig"))))


def test_declaracion() -> None:
    assert exporter("core.csv").extension == ".csv.zip"
    assert exporter("core.csv").media_type == "application/zip"
    assert importer("core.csv_pair").extensions == (".zip",)
    assert not importer("core.csv_pair").needs_mapping


def test_cabeceras_y_filas() -> None:
    raw = W(sample_graph())
    ents = rows(raw, "entities.csv")
    assert ents[0] == [
        "id",
        "type",
        "value",
        "x",
        "y",
        "note",
        "weight",
        "bookmark",
        "p:asn",
        "p:cdn",
        "p:registrar",
        "p:tags",
    ]
    assert ents[1][:8] == [
        "e1",
        "rastro.Domain",
        "Example.COM",
        "10.5",
        "'-3.0",
        "nota ñ €",
        "4",
        "red",
    ]
    assert ents[1][11] == '["a", "b"]'
    assert ents[2][3] == "" and ents[2][7] == ""
    links = rows(raw, "links.csv")
    assert links[0] == [
        "id",
        "source",
        "target",
        "label",
        "direction",
        "style",
        "thickness",
        "color",
        "count",
        "p:ttl",
    ]
    assert links[1][:9] == [
        "l1",
        "e1",
        "e2",
        "resuelve a",
        "forward",
        "dashed",
        "3",
        "#00ff00",
        "3",
    ]


def graph_with(entities: list[dict[str, Any]]) -> ExportGraph:
    g = sample_graph()
    return ExportGraph(**{**g.__dict__, "entities": entities, "links": []})


def ent(i: str, value: str, **kw: Any) -> dict[str, Any]:
    return {"id": i, "type_id": "rastro.Phrase", "value": value, "properties": {}, **kw}


def test_formulas_se_neutralizan_y_vuelven() -> None:
    nasty = ["=1+1", "+cmd", "-5", "@x", "\tx", "\rx", "normal", "a=b", "'=x", "'hola"]
    g = graph_with([ent(f"e{i}", v, note=v, properties={"p": v}) for i, v in enumerate(nasty)])
    raw = W(g)
    table = rows(raw, "entities.csv")
    for r in table[1:]:
        assert not r[2].startswith(("=", "+", "-", "@", "\t", "\r"))
    assert table[1][2] == "'=1+1"
    parsed = P(src(raw, "x.zip"))
    assert [e.value for e in parsed.entities] == nasty
    assert [e.note for e in parsed.entities] == nasty
    assert [e.properties["p"] for e in parsed.entities] == nasty


def test_ida_y_vuelta() -> None:
    parsed = P(src(W(sample_graph()), "x.zip"))
    e1, e2, e3 = parsed.entities
    assert (e1.ref, e1.type_id, e1.value, e1.x, e1.y, e1.note, e1.weight, e1.bookmark) == (
        "e1",
        "rastro.Domain",
        "Example.COM",
        10.5,
        -3.0,
        "nota ñ €",
        4,
        "red",
    )
    assert e1.properties == {"registrar": "ACME", "tags": ["a", "b"]}
    assert e2.properties == {"asn": "15133", "cdn": "false"}
    assert e2.x is None and e3.weight == 1
    ln = parsed.links[0]
    assert (
        ln.source,
        ln.target,
        ln.label,
        ln.direction,
        ln.style,
        ln.thickness,
        ln.color,
        ln.count,
    ) == ("e1", "e2", "resuelve a", "forward", "dashed", 3, "#00ff00", 3)
    assert ln.properties == {"ttl": "300"}
    assert not parsed.skipped


def test_links_es_opcional() -> None:
    files = read_zip(W(sample_graph()))
    parsed = P(src(make_zip({"entities.csv": files["entities.csv"]}), "x.zip"))
    assert len(parsed.entities) == 3 and parsed.links == []


def test_filas_malas_se_saltan_con_su_numero() -> None:
    ents = "id,type,value,x\na,rastro.Phrase,uno,1\nb,rastro.Phrase,,2\nc,rastro.Phrase,tres,xx\n"
    ents += "a,rastro.Phrase,otra,3\nd,,cuatro,4\n"
    links = "id,source,target,count\nl1,a,zz,1\nl2,a,a,uno\nl3,a,a,2\n"
    parsed = P(src(make_zip({"entities.csv": ents, "links.csv": links}), "x.zip"))
    assert [e.ref for e in parsed.entities] == ["a"]
    assert sorted(s.row for s in parsed.skipped if "entities" in s.reason) == [3, 4, 5, 6]
    assert sorted(s.row for s in parsed.skipped if "links" in s.reason) == [2, 3]
    assert len(parsed.links) == 1 and parsed.links[0].count == 2


def test_falta_entities_o_columnas() -> None:
    with pytest.raises(FormatError) as exc:
        P(src(make_zip({"otro.csv": "a"}), "x.zip"))
    assert exc.value.code == "csv_pair_missing"
    with pytest.raises(FormatError) as exc:
        P(src(make_zip({"entities.csv": "id,nombre\n1,2\n"}), "x.zip"))
    assert exc.value.code == "bad_header"


def test_zip_malicioso_es_error_de_formato() -> None:
    with pytest.raises(FormatError) as exc:
        P(src(make_zip({"../entities.csv": "x"}), "x.zip"))
    assert exc.value.code == "zip_path"
