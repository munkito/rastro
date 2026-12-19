"""Procedencia en .rastro: forma real del motor (lista de registros), tope y presupuesto."""

import gzip
import hashlib
import json
from typing import Any

import pytest
from fmt_helpers import exporter, importer, make_zip, read_zip, sample_graph, src

from rastro_sdk.formats import ExportGraph
from rastro_sdk.safe_io import FormatError, Limits

W = exporter("core.rastro").write
P = importer("core.rastro").parse


def patch(mp: pytest.MonkeyPatch, name: str, value: Any) -> None:
    """Cambia una global del módulo del plugin (se carga fuera de `sys.modules`)."""
    mp.setitem(P.__globals__, name, value)


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def rebuilt(files: dict[str, bytes]) -> bytes:
    files = {k: v for k, v in files.items() if k != "manifest.json"}
    manifest = {
        "format": "rastro",
        "version": 1,
        "meta": {},
        "files": {n: {"sha256": sha(b), "size": len(b)} for n, b in files.items()},
    }
    files["manifest.json"] = json.dumps(manifest).encode()
    return make_zip(dict(files))  # type: ignore[arg-type]


def engine_graph() -> ExportGraph:
    """Como lo entrega `gather`: el estado del motor lleva REGISTROS, no ids, en cada objeto."""
    g = sample_graph()

    def real(obj: dict[str, Any]) -> dict[str, Any]:
        return {
            **obj,
            "provenance": [g.provenance[p] if isinstance(p, str) else p for p in obj["provenance"]],
        }

    ents = [real(e) for e in g.entities]
    links = [real(ln) for ln in g.links]
    return ExportGraph(**{**g.__dict__, "entities": ents, "links": links})


def test_forma_real_del_motor_ida_y_vuelta() -> None:
    g = engine_graph()
    assert isinstance(g.entities[0]["provenance"][0], dict)
    out = W(g)
    gj = json.loads(read_zip(out)["graph.json"])
    assert all(isinstance(p, str) for e in gj["entities"] for p in e["provenance"])
    parsed = P(src(out, "x.rastro"))
    assert parsed.skipped == []
    assert len(parsed.entities) == 3 and len(parsed.links) == 2
    assert [p["id"] for p in parsed.entities[0].provenance] == ["p1", "p2"]
    assert parsed.links[0].provenance[0]["transform_id"] == "core.dns.domain_to_ipv4"


def test_registro_en_linea_que_no_esta_en_el_mapa() -> None:
    g = engine_graph()
    g = ExportGraph(**{**g.__dict__, "provenance": {}})
    parsed = P(src(W(g), "x.rastro"))
    assert len(parsed.entities) == 3
    assert [p["id"] for p in parsed.entities[0].provenance] == ["p1", "p2"]


def test_referencias_repetidas_se_deduplican_y_se_topan() -> None:
    files = read_zip(W(sample_graph()))
    gj = json.loads(files["graph.json"])
    gj["entities"][0]["provenance"] = ["p1"] * 50_000
    gj["provenance"].update({f"q{i}": {"id": f"q{i}", "transform_id": "t"} for i in range(500)})
    files["graph.json"] = json.dumps(gj).encode()
    parsed = P(src(rebuilt(files), "x.rastro"))
    assert len(parsed.entities[0].provenance) == 1  # una sola: son la misma
    gj["entities"][0]["provenance"] = [f"q{i}" for i in range(500)]
    files["graph.json"] = json.dumps(gj).encode()
    parsed = P(src(rebuilt(files), "x.rastro"))
    assert len(parsed.entities[0].provenance) == 100
    assert any("procedencia" in w.lower() for w in parsed.warnings)


def test_tope_total_de_procedencia_por_importacion(monkeypatch: pytest.MonkeyPatch) -> None:
    files = read_zip(W(sample_graph()))
    gj = json.loads(files["graph.json"])
    n = 5
    gj["provenance"].update({f"q{i}": {"id": f"q{i}", "transform_id": "t"} for i in range(n)})
    for e in gj["entities"]:
        e["provenance"] = [f"q{i}" for i in range(n)]
    files["graph.json"] = json.dumps(gj).encode()
    patch(monkeypatch, "MAX_PROVENANCE_TOTAL", 8)
    parsed = P(src(rebuilt(files), "x.rastro"))
    total = sum(len(e.provenance) for e in parsed.entities) + sum(
        len(ln.provenance) for ln in parsed.links
    )
    assert total <= 8
    assert any("procedencia" in w.lower() for w in parsed.warnings)


def test_graph_json_demasiado_grande_se_rechaza_antes_de_parsear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = W(sample_graph())
    patch(monkeypatch, "MAX_GRAPH_JSON", 100)
    real = P.__globals__["_json"]

    def guarded(body: bytes, what: str) -> Any:
        if what == "graph.json":
            raise AssertionError("graph.json se ha parseado antes de comprobar su tamaño")
        return real(body, what)

    patch(monkeypatch, "_json", guarded)
    with pytest.raises(FormatError) as exc:
        P(src(data, "x.rastro"))
    assert exc.value.code == "member_too_large"


def test_manifiesto_demasiado_grande_se_rechaza_antes_de_parsear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    patch(monkeypatch, "MAX_MANIFEST_JSON", 10)
    with pytest.raises(FormatError) as exc:
        P(src(W(sample_graph()), "x.rastro"))
    assert exc.value.code == "member_too_large"


def test_las_evidencias_comparten_presupuesto_con_el_resto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    files = read_zip(W(sample_graph()))
    body = b"x" * 1500
    files[f"evidences/{sha(body)}.gz"] = gzip.compress(body)
    data = rebuilt(files)
    assert P(src(data, "x.rastro")).evidences  # con el tope normal entra
    used = sum(len(v) for v in read_zip(data).values())
    patch(monkeypatch, "DEFAULT_LIMITS", Limits(zip_max_total=used + 100))
    with pytest.raises(FormatError) as exc:
        P(src(data, "x.rastro"))
    assert exc.value.code == "zip_bomb"
