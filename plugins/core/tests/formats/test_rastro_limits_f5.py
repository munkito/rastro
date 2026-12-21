"""Hallazgos F1, F5 y F6 del escaneo del 21/12/2026: presupuestos de memoria del `.rastro`."""

import json
from typing import Any

import pytest
from fmt_helpers import exporter, importer, read_zip, sample_graph, src
from test_rastro_provenance import P, W, patch, rebuilt

from rastro_sdk.safe_io import FormatError

assert exporter and importer


def _files() -> tuple[dict[str, bytes], dict[str, Any]]:
    files = read_zip(W(sample_graph()))
    return files, json.loads(files["graph.json"])


def test_f1_one_big_record_reused_is_charged_each_time(monkeypatch: pytest.MonkeyPatch) -> None:
    files, gj = _files()
    big = {"id": "big", "transform_id": "t", "parameters": {"x": "y" * 1000}}
    gj["provenance"]["big"] = big
    gj["entities"][0]["provenance"] = ["big"]
    gj["entities"][1]["provenance"] = ["big"]
    gj["entities"][2]["provenance"] = ["big"]
    files["graph.json"] = json.dumps(gj).encode()
    patch(monkeypatch, "MAX_PROVENANCE_BYTES", 2500)  # caben dos referencias, no tres
    parsed = P(src(rebuilt(files), "x.rastro"))
    kept = sum(len(e.provenance) for e in parsed.entities)
    assert kept == 2
    assert any("procedencia" in w.lower() for w in parsed.warnings)


def test_f5_schema_yaml_over_cap_rejected_before_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    files, _ = _files()
    files["entities-schema.yaml"] = b"[" + b"a," * 100 + b"a]"
    patch(monkeypatch, "MAX_SCHEMA_YAML", 50)

    def boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("yaml parseado antes de comprobar el tamaño")

    monkeypatch.setattr(P.__globals__["yaml"], "safe_load", boom)
    with pytest.raises(FormatError) as exc:
        P(src(rebuilt(files), "x.rastro"))
    assert exc.value.code == "member_too_large"


def test_f6_graph_json_container_count_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    files, gj = _files()
    gj["junk"] = [[] for _ in range(500)]
    files["graph.json"] = json.dumps(gj).encode()
    patch(monkeypatch, "MAX_GRAPH_CONTAINERS", 300)
    real = P.__globals__["_json"]

    def guarded(body: bytes, what: str) -> Any:
        if what == "graph.json":
            raise AssertionError("graph.json parseado antes de contar contenedores")
        return real(body, what)

    patch(monkeypatch, "_json", guarded)
    with pytest.raises(FormatError) as exc:
        P(src(rebuilt(files), "x.rastro"))
    assert exc.value.code == "member_too_large"
