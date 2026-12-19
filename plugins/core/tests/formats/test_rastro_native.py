"""Formato .rastro: ida y vuelta sin pérdida y lectura de ficheros correctos."""

import gzip
import json
from typing import Any

import yaml
from fmt_helpers import exporter, importer, read_zip, sample_graph, src

from rastro_sdk.formats import ExportGraph, ParsedGraph

W = exporter("core.rastro").write
P = importer("core.rastro").parse


def test_declaracion() -> None:
    assert exporter("core.rastro").extension == ".rastro"
    assert exporter("core.rastro").media_type == "application/zip"
    assert importer("core.rastro").extensions == (".rastro",)
    assert not importer("core.rastro").needs_mapping


def test_contenido_del_zip_y_manifiesto() -> None:
    files = read_zip(W(sample_graph(evidences=True)))
    names = list(files)
    assert names[-1] == "manifest.json"
    assert {"graph.json", "entities-schema.yaml", "icons/custom/x.svg"} <= set(names)
    assert sum(n.startswith("evidences/") and n.endswith(".gz") for n in names) == 1
    manifest = json.loads(files["manifest.json"])
    assert manifest["format"] == "rastro" and manifest["version"] == 1
    assert manifest["meta"] == {"rastro": "1.0"}
    assert set(manifest["files"]) == set(names) - {"manifest.json"}
    graph = json.loads(files["graph.json"])
    assert graph["format"] == "rastro-graph" and graph["version"] == 1
    assert graph["graph"] == {"name": "Mi grafo", "case": "Caso 1"}
    assert len(graph["entities"]) == 3 and set(graph["provenance"]) == {"p1", "p2"}
    types = yaml.safe_load(files["entities-schema.yaml"])
    assert [t["id"] for t in types] == ["rastro.Domain", "rastro.IPv4Address"]
    ev = next(n for n in names if n.startswith("evidences/"))
    assert gzip.decompress(files[ev]).startswith(b"cuerpo")


def test_exportar_es_determinista() -> None:
    assert W(sample_graph(evidences=True)) == W(sample_graph(evidences=True))


def test_sin_evidencias_por_defecto() -> None:
    files = read_zip(W(sample_graph()))
    assert not [n for n in files if n.startswith("evidences/")]


def test_importa_entidades_enlaces_y_procedencia() -> None:
    parsed = P(src(W(sample_graph(evidences=True)), "x.rastro"))
    assert [e.ref for e in parsed.entities] == ["e1", "e2", "e3"]
    e1 = parsed.entities[0]
    assert (e1.type_id, e1.value, e1.x, e1.y, e1.note) == (
        "rastro.Domain",
        "Example.COM",
        10.5,
        -3.0,
        "nota ñ €",
    )
    assert (e1.weight, e1.bookmark, e1.pinned) == (4, "red", True)
    assert e1.properties == {"registrar": "ACME", "tags": ["a", "b"]}
    assert e1.display_overrides == {"color": "#ff0000"} and e1.overlays == [{"kind": "flag"}]
    assert [p["id"] for p in e1.provenance] == ["p1", "p2"]
    assert parsed.entities[1].bookmark is None and parsed.entities[1].x is None
    assert parsed.entities[2].provenance == []
    l1 = parsed.links[0]
    assert (l1.source, l1.target, l1.label, l1.style, l1.thickness, l1.color) == (
        "e1",
        "e2",
        "resuelve a",
        "dashed",
        3,
        "#00ff00",
    )
    assert (l1.count, l1.manual, l1.properties) == (3, False, {"ttl": 300})
    assert l1.provenance[0]["transform_id"] == "core.dns.domain_to_ipv4"
    assert parsed.links[1].direction == "both" and parsed.links[1].manual
    assert [t["id"] for t in parsed.types_schema] == ["rastro.Domain", "rastro.IPv4Address"]
    assert len(parsed.evidences) == 1 and not parsed.skipped
    assert any("icono" in w.lower() for w in parsed.warnings)


def test_enlace_con_extremo_inexistente_se_salta() -> None:
    g = sample_graph()
    bad = {**g.links[0], "id": "l9", "target_id": "zzz"}
    g2 = ExportGraph(**{**g.__dict__, "links": [*g.links, bad]})
    parsed = P(src(W(g2), "x.rastro"))
    assert len(parsed.links) == 2
    assert [s.row for s in parsed.skipped] == [3] and "zzz" in parsed.skipped[0].reason


# --- ida y vuelta ---------------------------------------------------------------------------

VOLATILE = {"id", "created_by", "created_at", "updated_at", "value_norm"}


def normalise(raw: bytes) -> dict[str, Any]:
    gj = json.loads(read_zip(raw)["graph.json"])
    prov = gj["provenance"]
    index = {e["id"]: i for i, e in enumerate(gj["entities"])}

    def records(ids: list[str]) -> list[Any]:
        return sorted(
            ({k: v for k, v in prov[i].items() if k != "id"} for i in ids),
            key=lambda r: json.dumps(r, sort_keys=True),
        )

    ents = [
        {k: (records(v) if k == "provenance" else v) for k, v in e.items() if k not in VOLATILE}
        for e in gj["entities"]
    ]
    links = []
    for ln in gj["links"]:
        d = {k: v for k, v in ln.items() if k not in VOLATILE | {"source_id", "target_id"}}
        d["provenance"] = records(ln["provenance"])
        d["source"], d["target"] = index[ln["source_id"]], index[ln["target_id"]]
        links.append(d)
    return {"graph": gj["graph"], "entities": ents, "links": links}


def rebuild(parsed: ParsedGraph, template: ExportGraph) -> ExportGraph:
    prov: dict[str, dict[str, Any]] = {}

    def pids(records: list[dict[str, Any]]) -> list[str]:
        out = []
        for r in records:
            new = f"n{len(prov)}"
            prov[new] = {**r, "id": new}
            out.append(new)
        return out

    ids = {e.ref: f"new{i}" for i, e in enumerate(parsed.entities)}
    ents = [
        {
            "id": ids[e.ref],
            "type_id": e.type_id,
            "value": e.value,
            "value_norm": e.value.lower(),
            "properties": e.properties,
            "x": e.x,
            "y": e.y,
            "note": e.note,
            "weight": e.weight,
            "bookmark": e.bookmark,
            "display_overrides": e.display_overrides,
            "overlays": e.overlays,
            "pinned": e.pinned,
            "created_by": "otro",
            "created_at": "2030",
            "updated_at": "2030",
            "provenance": pids(e.provenance),
        }
        for e in parsed.entities
    ]
    links = [
        {
            "id": f"nl{i}",
            "source_id": ids[ln.source],
            "target_id": ids[ln.target],
            "label": ln.label,
            "direction": ln.direction,
            "style": ln.style,
            "thickness": ln.thickness,
            "color": ln.color,
            "properties": ln.properties,
            "count": ln.count,
            "manual": ln.manual,
            "provenance": pids(ln.provenance),
        }
        for i, ln in enumerate(parsed.links)
    ]
    return ExportGraph(
        name=template.name,
        case_name=template.case_name,
        entities=ents,
        links=links,
        provenance=prov,
        types={t["id"]: t for t in parsed.types_schema},
        icons=template.icons,
        evidences=parsed.evidences or None,
        meta=template.meta,
    )


def test_ida_y_vuelta_sin_perdida() -> None:
    g = sample_graph(evidences=True)
    first = W(g)
    parsed = P(src(first, "x.rastro"))
    second = W(rebuild(parsed, g))
    assert normalise(first) == normalise(second)
    assert read_zip(first)["entities-schema.yaml"] == read_zip(second)["entities-schema.yaml"]
    assert {n for n in read_zip(first) if n.startswith("evidences/")} == {
        n for n in read_zip(second) if n.startswith("evidences/")
    }
