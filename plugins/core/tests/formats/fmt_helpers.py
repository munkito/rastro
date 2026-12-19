"""Utilidades de las pruebas de formatos: carga de los plugins y datos de ejemplo."""

import hashlib
import io
import zipfile
from pathlib import Path
from typing import Any

from rastro_sdk.formats import ExporterSpec, ExportGraph, ImporterSpec, ImportSource
from rastro_sdk.formats_loader import load_formats
from rastro_sdk.loader import load_manifest

PKG = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
_LOADED: dict[str, Any] = {}


def importer(fid: str) -> ImporterSpec:
    if not _LOADED:
        imps, exps = load_formats(load_manifest(PKG))
        _LOADED["i"] = {s.id: s for s in imps}
        _LOADED["e"] = {s.id: s for s in exps}
    spec: ImporterSpec = _LOADED["i"][fid]
    return spec


def exporter(fid: str) -> ExporterSpec:
    importer("core.rastro")  # fuerza la carga
    spec: ExporterSpec = _LOADED["e"][fid]
    return spec


def src(data: bytes, filename: str, **kw: Any) -> ImportSource:
    return ImportSource(data=data, filename=filename, **kw)


def make_zip(files: dict[str, bytes | str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in files.items():
            zf.writestr(name, body)
    return buf.getvalue()


def read_zip(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def engine_shape(items: list[dict[str, Any]], prov: dict[str, Any]) -> list[dict[str, Any]]:
    """El motor guarda en cada objeto los REGISTROS de procedencia (dicts con `id`), no ids."""
    return [{**i, "provenance": [prov[p] for p in i.get("provenance") or []]} for i in items]


def sample_graph(*, evidences: bool = False) -> ExportGraph:
    """Un grafo variado: propiedades de varias clases, notas, marcadores, enlaces con count > 1."""
    ents: list[dict[str, Any]] = [
        {
            "id": "e1",
            "type_id": "rastro.Domain",
            "value": "Example.COM",
            "value_norm": "example.com",
            "properties": {"registrar": "ACME", "tags": ["a", "b"]},
            "x": 10.5,
            "y": -3.0,
            "note": "nota ñ €",
            "weight": 4,
            "bookmark": "red",
            "display_overrides": {"color": "#ff0000"},
            "overlays": [{"kind": "flag"}],
            "pinned": True,
            "created_by": "u1",
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-02T00:00:00Z",
            "provenance": ["p1", "p2"],
        },
        {
            "id": "e2",
            "type_id": "rastro.IPv4Address",
            "value": "93.184.216.34",
            "value_norm": "93.184.216.34",
            "properties": {"asn": 15133, "cdn": False},
            "x": None,
            "y": None,
            "note": "",
            "weight": 0,
            "bookmark": None,
            "display_overrides": None,
            "overlays": None,
            "pinned": False,
            "created_by": "u1",
            "created_at": "2026-01-01T00:00:01Z",
            "updated_at": "2026-01-01T00:00:01Z",
            "provenance": ["p1"],
        },
        {
            "id": "e3",
            "type_id": "rastro.Phrase",
            "value": "texto libre",
            "value_norm": "texto libre",
            "properties": {},
            "x": 1.0,
            "y": 2.0,
            "note": "",
            "weight": 1,
            "bookmark": None,
            "display_overrides": None,
            "overlays": None,
            "pinned": False,
            "created_by": "u2",
            "created_at": "2026-01-03T00:00:00Z",
            "updated_at": "2026-01-03T00:00:00Z",
            "provenance": [],
        },
    ]
    links: list[dict[str, Any]] = [
        {
            "id": "l1",
            "source_id": "e1",
            "target_id": "e2",
            "label": "resuelve a",
            "direction": "forward",
            "style": "dashed",
            "thickness": 3,
            "color": "#00ff00",
            "properties": {"ttl": 300},
            "count": 3,
            "manual": False,
            "provenance": ["p2"],
        },
        {
            "id": "l2",
            "source_id": "e2",
            "target_id": "e3",
            "label": "",
            "direction": "both",
            "style": "solid",
            "thickness": 1,
            "color": None,
            "properties": {},
            "count": 1,
            "manual": True,
            "provenance": [],
        },
    ]
    prov = {
        "p1": {"id": "p1", "source_name": "Importado de a.csv", "transform_id": "import.csv"},
        "p2": {
            "id": "p2",
            "source_name": "DNS",
            "transform_id": "core.dns.domain_to_ipv4",
            "run_id": "r1",
            "executed_by": "u1",
        },
    }
    types = {
        "rastro.Domain": {"id": "rastro.Domain", "display_name": "Dominio", "base": None},
        "rastro.IPv4Address": {"id": "rastro.IPv4Address", "display_name": "IPv4", "base": None},
    }
    body = b"cuerpo de evidencia " * 50
    ev = {hashlib.sha256(body).hexdigest(): body} if evidences else None
    return ExportGraph(
        name="Mi grafo",
        case_name="Caso 1",
        entities=engine_shape(ents, prov),
        links=engine_shape(links, prov),
        provenance=prov,
        types=types,
        icons={"custom/x.svg": b"<svg/>"},
        evidences=ev,
        meta={"rastro": "1.0"},
    )


def graph_with(entities: list[dict[str, Any]]) -> ExportGraph:
    g = sample_graph()
    return ExportGraph(**{**g.__dict__, "entities": entities, "links": []})


def ent(i: str, value: str, **kw: Any) -> dict[str, Any]:
    return {"id": i, "type_id": "rastro.Phrase", "value": value, "properties": {}, **kw}
