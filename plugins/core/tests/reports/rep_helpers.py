"""Utilidades de las pruebas de informes: carga de los plugins y un informe de ejemplo."""

import io
from pathlib import Path
from typing import Any

from rastro_sdk.formats import ExportGraph
from rastro_sdk.loader import load_manifest
from rastro_sdk.reports import ReportData, ReportWriterSpec
from rastro_sdk.reports_loader import load_reports

PKG = Path(__file__).resolve().parents[2]
_LOADED: dict[str, ReportWriterSpec] = {}
_MODS: dict[str, Any] = {}


def writer(rid: str) -> ReportWriterSpec:
    if not _LOADED:
        _LOADED.update({s.id: s for s in load_reports(load_manifest(PKG))})
    return _LOADED[rid]


def content_module() -> Any:
    """`reports/_content.py` como módulo suelto: no importa nada relativo, solo el SDK."""
    import importlib.util

    if "content" not in _MODS:
        spec = importlib.util.spec_from_file_location(
            "rep_content", PKG / "reports" / "_content.py"
        )
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _MODS["content"] = mod
    return _MODS["content"]


def png(w: int = 40, h: int = 20) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), (30, 120, 200)).save(buf, "PNG")
    return buf.getvalue()


def ent(i: str, type_id: str, value: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": i,
        "type_id": type_id,
        "value": value,
        "properties": {},
        "note": "",
        "weight": 0,
        "bookmark": None,
        "provenance": [],
    }
    return {**base, **kw}


def engine_shape(items: list[dict[str, Any]], prov: dict[str, Any]) -> list[dict[str, Any]]:
    """El motor guarda en cada objeto los REGISTROS de procedencia (dicts con `id`), no ids."""
    return [{**i, "provenance": [prov[p] for p in i.get("provenance") or []]} for i in items]


def sample_graph(entities: list[dict[str, Any]] | None = None) -> ExportGraph:
    ents = entities or [
        ent(
            "e1",
            "rastro.Domain",
            "ejemplo.com",
            properties={"fqdn": "ejemplo.com", "registrar": "ACME", "ns": ["a.ns", "b.ns"]},
            note="Dominio principal ñ",
            weight=4,
            bookmark="red",
            provenance=["p1"],
        ),
        ent(
            "e2",
            "rastro.IPv4Address",
            "93.184.216.34",
            properties={"address": "93.184.216.34", "asn": 15133},
        ),
        ent("e3", "rastro.IPv4Address", "10.0.0.1"),
    ]
    links = [{"id": "l1", "source_id": "e1", "target_id": "e2", "label": "resuelve a"}]
    prov = {
        "p1": {
            "id": "p1",
            "source_name": "DNS",
            "transform_id": "core.dns.domain_to_ipv4",
            "transform_version": "1.0.0",
            "executed_by": "ana",
            "executed_at": "2026-12-18T10:00:00Z",
            "source_url": "https://dns.example/q?name=ejemplo.com",
            "raw_response_sha256": "ab" * 32,
        }
    }
    types = {
        "rastro.Domain": {
            "id": "rastro.Domain",
            "display_name": "Dominio",
            "value_property": "fqdn",
        },
        "rastro.IPv4Address": {
            "id": "rastro.IPv4Address",
            "display_name": "Dirección IPv4",
            "value_property": "address",
        },
    }
    return ExportGraph(
        "Grafo 1", "Caso fraude", engine_shape(ents, prov), engine_shape(links, prov), prov, types
    )


def report(**kw: Any) -> ReportData:
    base: dict[str, Any] = {
        "case": {
            "name": "Caso fraude",
            "purpose": "Investigar un fraude",
            "legal_basis": "Interés legítimo",
            "review_at": "2027-06-01",
            "owner": "ana",
        },
        "graph": sample_graph(),
        "author": "ana",
        "generated_at": "2026-12-19T20:00:00+00:00",
        "image_png": png(),
    }
    return ReportData(**{**base, **kw})
