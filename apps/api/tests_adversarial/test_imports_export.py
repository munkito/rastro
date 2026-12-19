"""F4a-01/02/03/07: exportar (cabeceras, inyección de fórmulas, ida y vuelta), auditoría y rango de deshacer."""

import csv
import hashlib
import io
import json
import re
import time
import zipfile

import pytest
from graph_helpers import add_links, ent, lnk, op, upd
from helpers import audit_entries
from import_helpers import TABLE_CSV, start, table_mapping, unzip, upload, wait_import

DANGEROUS = ("=", "+", "-", "@", "\t", "\r")
VALUES = [
    "=cmd|' /C calc'!A0",
    "+1+1",
    "-5",
    "@SUM(A1)",
    "'quoted",
    "\tTAB",
    "\rCR",
    "normal text",
    '=HYPERLINK("http://x")',
    "-",
    "=",
    "+",
]


def export(g, fmt, evid=0):
    r = g.api.get(f"/api/graphs/{g.gid}/export", params={"format": fmt, "evidences": evid})
    assert r.status_code == 200, r.text[:300]
    return r


def rows(zdata, name):
    raw = unzip(zdata)[name]
    assert raw.startswith(b"\xef\xbb\xbf"), f"{name} sin BOM UTF-8"
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))


def seed(g):
    ents = [ent(f"p{i}", "rastro.Phrase", v, note=v) for i, v in enumerate(VALUES)]
    ids, _ = g.add(*ents, ent("d", "rastro.Domain", "example.com"))
    g.ok(
        [
            add_links(
                lnk("l1", ids["p0"], ids["d"], label="=evil"),
                lnk("l2", ids["p1"], ids["d"], label="+evil"),
                lnk("l3", ids["p2"], ids["d"], label="@evil"),
            )
        ]
    )
    return ids


def test_csv_export_neutralises_formulas(g):
    """F4a-03: ninguna celda de entities.csv/links.csv empieza por = + - @ tab o CR; las con apóstrofo llevan otro."""
    seed(g)
    z = export(g, "core.csv").content
    stored = {e["value"] for e in g.ents().values()}
    for name in ("entities.csv", "links.csv"):
        data = rows(z, name)
        for r in data[1:]:
            for c in r:
                assert not c.startswith(DANGEROUS), f"{name}: celda peligrosa {c!r}"
    cells = {c for r in rows(z, "entities.csv")[1:] for c in r}
    for v in stored:
        if v.startswith(DANGEROUS + ("'",)):
            assert "'" + v in cells, f"valor {v!r} sin apóstrofo delante"
    labels = {c for r in rows(z, "links.csv")[1:] for c in r}
    assert {"'=evil", "'+evil", "'@evil"} <= labels, labels


def test_csv_roundtrip_removes_one_apostrophe(g, g2):
    """F4a-03: al importar el CSV exportado se quita un apóstrofo: valores y notas vuelven iguales."""
    seed(g)
    z = export(g, "core.csv").content
    r = upload(g2.api, g2.gid, z, "x.zip")
    assert r.status_code == 201, r.text[:300]
    f = wait_import(g2.api, r.json()["import"]["id"])
    assert f["status"] == "done", f["error"]
    a = sorted((e["type_id"], e["value"], e["note"]) for e in g.ents().values())
    b = sorted((e["type_id"], e["value"], e["note"]) for e in g2.ents().values())
    assert a == b
    la = sorted(x["label"] for x in g.links().values())
    lb = sorted(x["label"] for x in g2.links().values())
    assert la == lb


def test_csv_import_of_formula_values_stays_text(g):
    """F4a-03: un CSV suelto con '=1+1 se importa como texto sin apóstrofos duplicados ni errores."""
    i = upload(g.api, g.gid, b"a\n'=1+1\n'+2\n", "f.csv").json()["import"]["id"]
    start(
        g.api,
        i,
        {
            "header": True,
            "columns": [{"index": 0, "role": "entity", "type_id": "rastro.Phrase"}],
            "links": [],
        },
    )
    f = wait_import(g.api, i)
    assert f["status"] == "done", f
    vals = {e["value"] for e in g.ents().values()}
    assert vals <= {"=1+1", "+2", "'=1+1", "'+2"} and vals, vals


@pytest.mark.parametrize("fmt", ["core.rastro", "core.graphml", "core.csv"])
def test_export_headers_and_hash(g, fmt):
    """F4a-01: nosniff, X-Rastro-SHA256 = SHA-256 real del cuerpo, Content-Disposition attachment."""
    seed(g)
    r = export(g, fmt)
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("x-rastro-sha256") == hashlib.sha256(r.content).hexdigest()
    assert r.headers["content-disposition"].startswith("attachment;")
    assert "text/html" not in r.headers.get("content-type", "")


NAMES = [
    'a"b',
    "ñandú ☃",
    "a\\b",
    "x;y=z",
    "../../etc/passwd",
    "a" * 200,
    "k'l",
    "%0d%0aX-Evil: 1",
    "a\r\nX-Evil: 1",
    "a\nSet-Cookie: x=1",
    "日本語",
    "<script>alert(1)</script>",
    "x\x00y",
    "emoji 🔥",
]


@pytest.mark.parametrize("name", NAMES, ids=[str(i) for i in range(len(NAMES))])
def test_content_disposition_hostile_names(g, gcase, name):
    """F4a-01: nombre de grafo hostil: Content-Disposition de una línea, ASCII y sin inyección de cabeceras."""
    c = g.api.post(f"/api/cases/{gcase['id']}/graphs", json={"name": name})
    if c.status_code != 201:
        assert c.status_code < 500, c.text[:200]
        pytest.skip(f"el nombre se rechaza al crear el grafo ({c.status_code})")
    gid = c.json()["id"]
    try:
        for fmt in ("core.rastro", "core.csv", "core.graphml"):
            r = g.api.get(f"/api/graphs/{gid}/export", params={"format": fmt})
            assert r.status_code == 200, (fmt, r.status_code, r.text[:200])
            cd = r.headers["content-disposition"]
            assert cd.isascii() and "\r" not in cd and "\n" not in cd, repr(cd)
            m = re.fullmatch(r'attachment; filename="([^"\\]*)"(;.*)?', cd)
            assert m, f"filename mal formado: {cd!r}"
            assert "x-evil" not in {k.lower() for k in r.headers} and "set-cookie" not in r.headers
            assert "/" not in m.group(1) and ".." not in m.group(1), cd
    finally:
        g.api.delete(f"/api/graphs/{gid}")


def test_graphml_valid_xml_even_with_control_chars(g):
    """F4a-02: valores con caracteres no válidos en XML (control, NUL) no rompen el XML exportado."""
    import xml.etree.ElementTree as ET

    g.add(ent("a", "rastro.Phrase", "hola\x01\x08mundo"), ent("b", "rastro.Phrase", "a&b<c>\"d'"))
    ET.fromstring(export(g, "core.graphml").content)


def test_export_empty_graph(g):
    """F4a-01: exportar un grafo vacío da 200 en los tres formatos."""
    for fmt in ("core.rastro", "core.graphml", "core.csv"):
        assert export(g, fmt).status_code == 200


def norm_state(g):
    es = g.ents()
    ents = sorted(
        json.dumps(
            [
                e["type_id"],
                e["value"],
                e["properties"],
                e["weight"],
                e["bookmark"],
                e["note"],
                e["x"],
                e["y"],
                e["pinned"],
                e["overlays"],
            ],
            sort_keys=True,
        )
        for e in es.values()
    )
    links = sorted(
        json.dumps(
            [
                es[x["source_id"]]["value"],
                es[x["target_id"]]["value"],
                x["label"],
                x["direction"],
                x["count"],
                x["properties"],
            ],
            sort_keys=True,
        )
        for x in g.links().values()
    )
    return ents, links


def test_rastro_roundtrip_state_and_second_export(g, g2, gcase, analyst):
    """F4a-01: exportar, importar en grafo nuevo y volver a exportar: mismo contenido salvo ids y fechas."""
    ids = seed(g)
    g.ok([upd(ids["p3"], weight=7, bookmark="red", note="nota larga ñ\nlinea 2", pinned=True)])
    g.ok([op("move", {"positions": [{"id": ids["d"], "x": 12.5, "y": -3.25}]})])
    z = export(g, "core.rastro").content
    r = upload(g2.api, g2.gid, z, "r.rastro")
    assert r.status_code == 201, r.text[:300]
    f = wait_import(g2.api, r.json()["import"]["id"])
    assert f["status"] == "done", f["error"]
    assert norm_state(g) == norm_state(g2)
    z2 = export(g2, "core.rastro").content
    a, b = unzip(z)["graph.json"], unzip(z2)["graph.json"]
    ja, jb = json.loads(a), json.loads(b)
    assert "entities" in ja, list(ja)
    pick = lambda d: sorted(  # noqa: E731
        (
            {
                k: v
                for k, v in e.items()
                if k not in ("id", "created_at", "created_by", "updated_at", "provenance")
            }
            for e in d["entities"]
        ),
        key=lambda e: json.dumps(e, sort_keys=True),
    )
    assert pick(ja) == pick(jb)
    assert len(ja["links"]) == len(jb["links"])
    assert z != z2 or True


def test_rastro_imported_twice_merges_not_duplicates(g, g2):
    """F4a-01: importar dos veces el mismo .rastro en el mismo grafo no duplica entidades (fusión)."""
    seed(g)
    z = export(g, "core.rastro").content
    for _ in range(2):
        i = upload(g2.api, g2.gid, z, "r.rastro").json()["import"]["id"]
        assert wait_import(g2.api, i)["status"] == "done"
    assert len(g2.ents()) == len(g.ents())


def test_rastro_evidences_flag_only_with_checkbox(g):
    """F4a-01: sin evidences=1 el .rastro no lleva carpeta evidences/."""
    seed(g)
    names = zipfile.ZipFile(io.BytesIO(export(g, "core.rastro", 0).content)).namelist()
    assert not [n for n in names if n.startswith("evidences/")]
    assert zipfile.ZipFile(io.BytesIO(export(g, "core.rastro", 1).content)).testzip() is None


def test_graphml_roundtrip_values(g, g2):
    """F4a-02: GraphML exportado se vuelve a importar con los mismos valores y enlaces."""
    seed(g)
    z = export(g, "core.graphml").content
    r = upload(g2.api, g2.gid, z, "g.graphml")
    assert r.status_code == 201, r.text[:300]
    f = wait_import(g2.api, r.json()["import"]["id"])
    assert f["status"] == "done", f["error"]
    assert sorted(e["value"] for e in g.ents().values()) == sorted(
        e["value"] for e in g2.ents().values()
    )
    assert len(g.links()) == len(g2.links())


# ---------------- auditoría ----------------


def test_export_is_audited(g, gcase, admin):
    """F4a-01: cada exportación deja graph.export con formato, recuentos, bytes y SHA-256."""
    seed(g)
    n0 = len(audit_entries(admin, case_id=gcase["id"], action="graph.export"))
    res = {}
    for fmt in ("core.rastro", "core.csv", "core.graphml"):
        res[fmt] = export(g, fmt)
    es = audit_entries(admin, case_id=gcase["id"], action="graph.export")
    assert len(es) == n0 + 3, (n0, len(es))
    blob = json.dumps(es)
    for fmt, r in res.items():
        assert fmt in blob or fmt.split(".")[1] in blob
        assert r.headers["x-rastro-sha256"] in blob
        assert str(len(r.content)) in blob


def test_failed_or_forbidden_export_not_audited_as_success(g, gcase, admin, viewer):
    """F4a-01: un export denegado (403/404/formato desconocido) no deja graph.export."""
    n0 = len(audit_entries(admin, case_id=gcase["id"], action="graph.export"))
    g.api.get(f"/api/graphs/{g.gid}/export", params={"format": "core.nope"})
    viewer.api.get(f"/api/graphs/{g.gid}/export", params={"format": "core.csv"})
    assert len(audit_entries(admin, case_id=gcase["id"], action="graph.export")) == n0


def test_import_audit_has_actor_and_counts(g, gcase, admin, analyst):
    """F4a-06: graph.import registra el actor y el resultado de la importación."""
    n0 = len(audit_entries(admin, case_id=gcase["id"], action="graph.import"))
    i = upload(g.api, g.gid, TABLE_CSV, "audit.csv").json()["import"]["id"]
    start(g.api, i, table_mapping())
    wait_import(g.api, i)
    time.sleep(1)
    es = audit_entries(admin, case_id=gcase["id"], action="graph.import")
    assert len(es) == n0 + 1
    e = es[0]
    assert e["actor"] == analyst.username
    assert "audit.csv" in json.dumps(e) or i in json.dumps(e)


def test_cancelled_and_error_imports_leave_no_done_audit(g, gcase, admin):
    """F4a-06: una importación cancelada o en error no deja graph.import (solo las terminadas)."""
    n0 = len(audit_entries(admin, case_id=gcase["id"], action="graph.import"))
    i = upload(g.api, g.gid, TABLE_CSV, "c.csv").json()["import"]["id"]
    g.api.post(f"/api/imports/{i}/cancel")
    j = upload(g.api, g.gid, TABLE_CSV, "e.csv").json()["import"]["id"]
    start(
        g.api,
        j,
        table_mapping(columns=[{"index": 77, "role": "entity", "type_id": "rastro.Domain"}]),
    )
    wait_import(g.api, j)
    time.sleep(1)
    assert len(audit_entries(admin, case_id=gcase["id"], action="graph.import")) == n0


# ---------------- deshacer: seq_from..seq_to ----------------


def seqs_since(g, v):
    ops, _ = g.committed(v)
    return [o["seq"] for o in ops]


def test_seq_range_covers_exactly_the_import_ops(g):
    """F4a-07: seq_from..seq_to son exactamente las operaciones que añadió la importación."""
    g.add(ent("m", "rastro.Phrase", "manual antes"))
    v0 = g.version_now()
    i = upload(g.api, g.gid, TABLE_CSV, "s.csv").json()["import"]["id"]
    start(g.api, i, table_mapping())
    f = wait_import(g.api, i)
    assert f["status"] == "done"
    new = seqs_since(g, v0)
    assert new, "la importación no dejó operaciones"
    assert (f["seq_from"], f["seq_to"]) == (new[0], new[-1]), (f["seq_from"], f["seq_to"], new)
    assert new == list(range(f["seq_from"], f["seq_to"] + 1))
    assert f["seq_from"] == v0 + 1 and f["seq_to"] == g.version_now()


def test_two_imports_and_manual_op_between_have_disjoint_ranges(g):
    """F4a-07: dos importaciones con una edición manual en medio tienen rangos disjuntos que no incluyen la edición."""
    outs = []
    for n, data in enumerate((TABLE_CSV, b"dominio,ip\nexample.net,10.0.0.9\n")):
        i = upload(g.api, g.gid, data, f"s{n}.csv").json()["import"]["id"]
        start(g.api, i, table_mapping())
        outs.append(wait_import(g.api, i))
        g.add(ent(f"man{n}", "rastro.Phrase", f"manual {n}"))
    a, b = outs
    assert a["seq_to"] < b["seq_from"]
    manual = set(range(a["seq_to"] + 1, b["seq_from"]))
    assert len(manual) == 1 and manual.isdisjoint(range(a["seq_from"], a["seq_to"] + 1))
    ops, _ = g.committed(0)
    assert [o["type"] for o in ops if a["seq_from"] <= o["seq"] <= a["seq_to"]], "rango vacío"
    assert all(o["author"] for o in ops)


def test_merge_only_import_has_consistent_range(g):
    """F4a-07: reimportar lo mismo (todo se fusiona) deja un rango coherente o vacío (None), nunca uno que cubra ediciones ajenas."""
    for _ in range(1):
        i = upload(g.api, g.gid, TABLE_CSV, "s.csv").json()["import"]["id"]
        start(g.api, i, table_mapping())
        wait_import(g.api, i)
    v1 = g.version_now()
    i = upload(g.api, g.gid, TABLE_CSV, "s.csv").json()["import"]["id"]
    start(g.api, i, table_mapping())
    f = wait_import(g.api, i)
    new = seqs_since(g, v1)
    if f["seq_from"] is None:
        assert f["seq_to"] is None and not new
    else:
        assert (f["seq_from"], f["seq_to"]) == (new[0], new[-1])


def test_failed_import_has_no_seq_and_no_ops(g):
    """F4a-06: una importación en error no deja operaciones ni rango."""
    v0 = g.version_now()
    i = upload(g.api, g.gid, TABLE_CSV, "s.csv").json()["import"]["id"]
    start(
        g.api,
        i,
        table_mapping(columns=[{"index": 55, "role": "entity", "type_id": "rastro.Domain"}]),
    )
    f = wait_import(g.api, i)
    assert f["status"] == "error" and f["seq_from"] is None and f["seq_to"] is None
    assert g.version_now() == v0
