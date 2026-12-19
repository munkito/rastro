"""Importar .mtgx: ZIP con GraphML propio, equivalencias de tipos y tipos desconocidos."""

from pathlib import Path

import pytest
import yaml
from fmt_helpers import FIXTURES, PKG, importer, make_zip, src

from rastro_sdk.loader import load_catalog
from rastro_sdk.safe_io import FormatError

SPEC = importer("core.mtgx")
XML = (FIXTURES / "maltego_like.graphml").read_bytes()
MTGX = make_zip({"Graphs/Graph1.graphml": XML, "Icons/x.png": b"no se lee"})


def test_declaracion() -> None:
    assert SPEC.extensions == (".mtgx",) and SPEC.needs_mapping
    assert SPEC.preview_func is not None


def test_tabla_de_equivalencias_usa_tipos_que_existen() -> None:
    table = yaml.safe_load(Path(PKG / "formats" / "mtgx_types.yaml").read_text())
    catalog = load_catalog([PKG])
    assert len(table) >= 25
    for source, entry in table.items():
        assert source.startswith("maltego."), source
        assert entry["rastro"] in catalog, entry
        assert entry["value"]


def test_vista_previa() -> None:
    pv = SPEC.preview_func(src(MTGX, "a.mtgx"))  # type: ignore[misc]
    assert pv.types_found == {
        "maltego.Domain": 1,
        "maltego.IPv4Address": 1,
        "custom.Widget": 1,
        "maltego.Phrase": 1,
    }
    assert pv.suggested == {
        "types": {
            "maltego.Domain": "rastro.Domain",
            "maltego.IPv4Address": "rastro.IPv4Address",
            "custom.Widget": "rastro.Unknown",
            "maltego.Phrase": "rastro.Phrase",
        }
    }


def test_importa_con_la_tabla() -> None:
    g = SPEC.parse(src(MTGX, "a.mtgx", mapping={}))
    dom, ip, widget = g.entities
    assert (dom.type_id, dom.value) == ("rastro.Domain", "example.org")
    assert dom.properties == {"fqdn": "example.org", "whois-info": "sin datos", "visits": 7}
    assert (ip.type_id, ip.value) == ("rastro.IPv4Address", "192.0.2.7")
    assert (widget.type_id, widget.value) == ("rastro.Unknown", "W-123")
    assert widget.properties == {"serial": "W-123", "owner": "ana", "tipo_origen": "custom.Widget"}
    assert "tipo_origen" not in dom.properties
    assert len(g.entities) == 3
    assert [s.reason for s in g.skipped if "sin valor" in s.reason]
    l1, l2 = g.links
    assert (l1.source, l1.target, l1.label) == (dom.ref, ip.ref, "resuelve a")
    assert l1.properties == {"maltego.link.manual.type": "manual"}
    assert l2.label == "" and l2.target == widget.ref
    assert any("extremo" in s.reason for s in g.skipped)


def test_mapeo_sobrescribe_la_tabla() -> None:
    m = {"types": {"maltego.Domain": "rastro.DNSName", "custom.Widget": "rastro.Device"}}
    g = SPEC.parse(src(MTGX, "a.mtgx", mapping=m))
    assert [e.type_id for e in g.entities] == [
        "rastro.DNSName",
        "rastro.IPv4Address",
        "rastro.Device",
    ]
    assert g.entities[2].value == "W-123" and "tipo_origen" not in g.entities[2].properties


def test_mapeo_invalido() -> None:
    for bad in ({"types": []}, {"types": {"a": 1}}, {"types": {"a": ""}}):
        with pytest.raises(FormatError) as exc:
            SPEC.parse(src(MTGX, "a.mtgx", mapping=bad))
        assert exc.value.code == "bad_mapping"


def test_sin_grafos() -> None:
    with pytest.raises(FormatError) as exc:
        SPEC.parse(src(make_zip({"Otro/a.txt": "x"}), "a.mtgx"))
    assert exc.value.code == "mtgx_empty"


def test_varios_grafos_no_mezclan_ids() -> None:
    data = make_zip({"Graphs/A.graphml": XML, "Graphs/B.graphml": XML})
    g = SPEC.parse(src(data, "a.mtgx"))
    assert len(g.entities) == 6 and len({e.ref for e in g.entities}) == 6
    assert len(g.links) == 4


def test_zip_y_xml_hostiles() -> None:
    with pytest.raises(FormatError) as exc:
        SPEC.parse(src(make_zip({"../Graphs/a.graphml": XML}), "a.mtgx"))
    assert exc.value.code == "zip_path"
    evil = b'<!DOCTYPE g [<!ENTITY x SYSTEM "file:///etc/passwd">]><graphml/>'
    with pytest.raises(FormatError) as exc:
        SPEC.parse(src(make_zip({"Graphs/a.graphml": evil}), "a.mtgx"))
    assert exc.value.code == "xml_forbidden"
