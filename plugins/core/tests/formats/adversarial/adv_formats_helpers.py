"""Utilidades compartidas de las pruebas adversariales de formatos (sin pruebas)."""

import hashlib
import io
import json
import math
import time
import tracemalloc
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from rastro_sdk.formats import ExportGraph, ImportSource, ParsedGraph
from rastro_sdk.formats_loader import load_formats
from rastro_sdk.loader import load_manifest
from rastro_sdk.safe_io import FormatError

PKG = Path(__file__).resolve().parents[3]
MB = 2**20
_L: dict[str, Any] = {}


def spec(fid: str) -> Any:
    if not _L:
        imps, exps = load_formats(load_manifest(PKG))
        _L.update({s.id: s for s in imps})
        _L.update({"exp:" + s.id: s for s in exps})
    return _L[fid]


def parse(
    fid: str, data: bytes, filename: str = "x", mapping: Any = None, **opts: Any
) -> ParsedGraph:
    return spec(fid).parse(
        ImportSource(data=data, filename=filename, mapping=mapping, options=opts)
    )


def preview(fid: str, data: bytes, filename: str) -> Any:
    return spec(fid).preview_func(ImportSource(data=data, filename=filename))


@contextmanager
def bounded(max_mb: int = 300, max_s: float = 20.0):
    tracemalloc.start()
    t0 = time.monotonic()
    try:
        yield
    finally:
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    assert peak < max_mb * MB, f"pico de memoria {peak / MB:.0f} MB"
    assert time.monotonic() - t0 < max_s, "tardó demasiado"


def only_format_error(fn, *a: Any, **k: Any) -> Any:
    """Llama; vale devolver algo o lanzar FormatError, nada más."""
    try:
        return fn(*a, **k)
    except FormatError as e:
        assert e.code and e.code.replace("_", "").isalnum()
        return None


def zip_of(files: dict[str, bytes | str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for n, b in files.items():
            zf.writestr(n, b)
    return buf.getvalue()


def unzip(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def base_graph(**kw: Any) -> ExportGraph:
    ents = [
        {"id": "e1", "type_id": "rastro.Domain", "value": "a.com", "value_norm": "a.com", "properties": {"k": "v"},
         "x": 1.0, "y": 2.0, "note": "n", "weight": 1, "bookmark": None},
        {"id": "e2", "type_id": "rastro.Domain", "value": "b.com", "value_norm": "b.com", "properties": {},
         "x": None, "y": None, "note": "", "weight": 0, "bookmark": None},
    ]  # fmt: skip
    links = [
        {
            "id": "l1",
            "source_id": "e1",
            "target_id": "e2",
            "label": "x",
            "direction": "forward",
            "count": 2,
            "properties": {},
        }
    ]
    return ExportGraph(name="g", case_name="c", entities=kw.get("entities", ents), links=kw.get("links", links),
                       provenance={}, types={}, evidences=kw.get("evidences"))  # fmt: skip


def rastro_bytes(**kw: Any) -> bytes:
    return spec("exp:core.rastro").write(base_graph(**kw))


def rehash(files: dict[str, bytes]) -> dict[str, bytes]:
    """Devuelve los miembros con un manifest.json coherente con ellos."""
    m = json.loads(files["manifest.json"])
    m["files"] = {
        n: {"sha256": hashlib.sha256(b).hexdigest(), "size": len(b)}
        for n, b in files.items()
        if n != "manifest.json"
    }
    return {**files, "manifest.json": json.dumps(m).encode()}


def with_graph(obj: Any, raw: bytes | None = None) -> bytes:
    files = unzip(rastro_bytes())
    files["graph.json"] = raw if raw is not None else json.dumps(obj).encode()
    return zip_of(rehash(files))


def graph_obj() -> dict:
    return json.loads(unzip(rastro_bytes())["graph.json"])


def assert_consistent(pg: ParsedGraph) -> None:
    refs = [e.ref for e in pg.entities]
    assert len(refs) == len(set(refs)), "refs duplicadas"
    for lk in pg.links:
        assert lk.source in refs and lk.target in refs, "enlace a ref inexistente"
    for e in pg.entities:
        for v in (e.x, e.y):
            assert v is None or math.isfinite(v), "coordenada NaN/Infinity"
    for k, body in pg.evidences.items():
        assert hashlib.sha256(body).hexdigest() == k, "evidencia con nombre distinto de su hash"
