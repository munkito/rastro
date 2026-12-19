"""Formato nativo `.rastro`: ZIP con manifiesto, grafo, esquema de tipos, iconos y evidencias.

Ida y vuelta sin pérdida (F4a-PLAN §1.4). Al importar se comprueba todo el manifiesto antes de
usar ningún dato.
"""

import gzip
import io
import json
import re
import zipfile
from typing import Any

import yaml

from rastro_sdk import formats
from rastro_sdk.formats import (
    ExportGraph,
    ImportSource,
    ParsedEntity,
    ParsedGraph,
    ParsedLink,
    Skipped,
    exporter,
    importer,
)
from rastro_sdk.safe_io import DEFAULT_LIMITS, FormatError, open_zip

from ._common import check_cap, dumps, gunzip_bounded, plain, put, sha256_hex, to_float

GRAPH_FORMAT = "rastro-graph"
MANIFEST_FORMAT = "rastro"
VERSION = 1
MAX_GRAPH_JSON = 64 * 1024 * 1024  # json.loads cuesta ~5x en memoria; el worker tiene 1 GB
_EVIDENCE = re.compile(r"^evidences/([0-9a-f]{64})\.gz$")


# --- Exportar --------------------------------------------------------------------------------


def _icon_name(path: str) -> str:
    clean = path.lstrip("/")
    if ".." in clean.split("/") or "\\" in clean:
        raise ValueError(f"ruta de icono no válida: {path!r}")
    return f"icons/{clean}"


@exporter(
    id="core.rastro",
    display_name="Rastro (.rastro)",
    extension=".rastro",
    media_type="application/zip",
)
def write(graph: ExportGraph) -> bytes:
    members: dict[str, bytes] = {}
    members["graph.json"] = dumps(
        {
            "format": GRAPH_FORMAT,
            "version": VERSION,
            "graph": {"name": graph.name, "case": graph.case_name},
            "entities": plain(list(graph.entities)),
            "links": plain(list(graph.links)),
            "provenance": plain(dict(graph.provenance)),
        }
    )
    types = sorted((plain(t) for t in graph.types.values()), key=lambda t: str(t.get("id", "")))
    members["entities-schema.yaml"] = yaml.safe_dump(
        types, allow_unicode=True, sort_keys=True
    ).encode()
    for path, body in sorted(graph.icons.items()):
        members[_icon_name(path)] = body
    for digest, body in sorted((graph.evidences or {}).items()):
        if body is not None:
            members[f"evidences/{digest}.gz"] = gzip.compress(body, mtime=0)
    manifest = {
        "format": MANIFEST_FORMAT,
        "version": VERSION,
        "meta": plain(dict(graph.meta)),
        "files": {n: {"sha256": sha256_hex(b), "size": len(b)} for n, b in members.items()},
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, body in members.items():
            put(zf, name, body, stored=name.startswith("evidences/"))
        put(zf, "manifest.json", dumps(manifest))
    return buf.getvalue()


# --- Importar --------------------------------------------------------------------------------


def _json(body: bytes, what: str) -> Any:
    try:
        return json.loads(body)
    except ValueError:
        raise FormatError("json_invalid", f"{what} no es JSON válido") from None


def _check_version(doc: Any, fmt: str, what: str) -> None:
    if not isinstance(doc, dict) or doc.get("format") != fmt:
        raise FormatError("not_rastro", f"{what} no tiene el formato {fmt!r}")
    ver = doc.get("version")
    if ver != VERSION or isinstance(ver, bool):
        raise FormatError("unsupported_version", f"{what}: versión {ver!r} no soportada")


def _verified_members(data: bytes) -> dict[str, bytes]:
    z = open_zip(data)
    names = z.names()
    if "manifest.json" not in names:
        raise FormatError("manifest_missing", "Falta manifest.json")
    manifest = _json(z.read("manifest.json"), "manifest.json")
    _check_version(manifest, MANIFEST_FORMAT, "manifest.json")
    listed = manifest.get("files")
    if not isinstance(listed, dict) or not all(
        isinstance(v, dict) and isinstance(v.get("sha256"), str) for v in listed.values()
    ):
        raise FormatError("manifest_invalid", "manifest.json: lista de ficheros no válida")
    for name in names:
        if name != "manifest.json" and name not in listed:
            raise FormatError("unlisted_member", f"{name!r} no está en el manifiesto")
    for name in listed:
        if name not in names:
            raise FormatError("missing_member", f"Falta {name!r}, que lista el manifiesto")
    out: dict[str, bytes] = {}
    for name, entry in listed.items():
        body = z.read(name)
        if sha256_hex(body) != entry["sha256"] or entry.get("size", len(body)) != len(body):
            raise FormatError("hash_mismatch", f"{name!r} no coincide con el manifiesto")
        out[name] = body
    return out


def _entity(raw: Any, prov: dict[str, Any], missing: list[str], row: int) -> ParsedEntity:
    if not isinstance(raw, dict):
        raise ValueError("no es un objeto")
    ref, type_id, value = raw.get("id"), raw.get("type_id"), raw.get("value")
    if not ref or not isinstance(type_id, str) or not isinstance(value, str):
        raise ValueError("faltan id, type_id o value")
    props = raw.get("properties")
    overrides, overlays = raw.get("display_overrides"), raw.get("overlays")
    return ParsedEntity(
        ref=str(ref),
        type_id=type_id,
        value=value,
        properties=props if isinstance(props, dict) else {},
        x=_num(raw.get("x")),
        y=_num(raw.get("y")),
        note=str(raw.get("note") or ""),
        weight=int(raw.get("weight") or 0),
        bookmark=raw["bookmark"] if isinstance(raw.get("bookmark"), str) else None,
        display_overrides=overrides if isinstance(overrides, dict) else None,
        overlays=overlays if isinstance(overlays, list) else None,
        pinned=bool(raw.get("pinned")),
        provenance=_records(raw, prov, missing),
        row=row,
    )


def _num(v: Any) -> float | None:
    return to_float(v)


def _records(raw: dict[str, Any], prov: dict[str, Any], missing: list[str]) -> list[dict[str, Any]]:
    out = []
    for pid in raw.get("provenance") or []:
        rec = prov.get(pid)
        if isinstance(rec, dict):
            out.append(rec)
        else:
            missing.append(str(pid))
    return out


def _types_schema(body: bytes, warnings: list[str]) -> list[dict[str, Any]]:
    try:
        doc = yaml.safe_load(body)
    except yaml.YAMLError:
        doc = None
    if not isinstance(doc, list) or not all(isinstance(t, dict) for t in doc):
        warnings.append("entities-schema.yaml no es una lista de tipos; se ignora.")
        return []
    return doc


def _evidences(members: dict[str, bytes]) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    spent = 0
    for name, body in members.items():
        m = _EVIDENCE.match(name)
        if not m:
            continue
        plainbody = gunzip_bounded(body, DEFAULT_LIMITS.zip_max_total - spent)
        spent += len(plainbody)
        if sha256_hex(plainbody) != m.group(1):
            raise FormatError("hash_mismatch", f"La evidencia {name!r} no coincide con su hash")
        out[m.group(1)] = plainbody
    return out


@importer(id="core.rastro", display_name="Rastro (.rastro)", extensions=[".rastro"])
def parse(src: ImportSource) -> ParsedGraph:
    members = _verified_members(src.data)
    if "graph.json" not in members:
        raise FormatError("missing_member", "Falta graph.json")
    doc = _json(members["graph.json"], "graph.json")
    _check_version(doc, GRAPH_FORMAT, "graph.json")
    if len(members["graph.json"]) > MAX_GRAPH_JSON:
        raise FormatError("too_big", "graph.json es demasiado grande")
    for key, limit, what in (
        ("entities", formats.MAX_PARSED_ENTITIES, "entidades"),
        ("links", formats.MAX_PARSED_LINKS, "enlaces"),
    ):
        items = doc.get(key)
        check_cap(len(items) if isinstance(items, list) else 0, limit, what)
    out = ParsedGraph()
    prov = doc.get("provenance") if isinstance(doc.get("provenance"), dict) else {}
    missing: list[str] = []
    seen: set[str] = set()
    for i, raw in enumerate(doc.get("entities") or [], 1):
        try:
            ent = _entity(raw, prov, missing, i)
        except (ValueError, TypeError) as exc:
            out.skipped.append(Skipped(i, f"Entidad {i}: {exc}"))
            continue
        if ent.ref in seen:
            out.skipped.append(Skipped(i, f"Entidad {i}: id repetido {ent.ref!r}"))
            continue
        seen.add(ent.ref)
        out.entities.append(ent)
    for i, raw in enumerate(doc.get("links") or [], 1):
        try:
            _link(raw, i, seen, prov, missing, out)
        except (ValueError, TypeError) as exc:
            out.skipped.append(Skipped(i, f"Enlace {i}: {exc}"))
    if missing:
        out.warnings.append(f"{len(missing)} referencias a procedencia sin registro; se ignoran.")
    schema = members.get("entities-schema.yaml")
    out.types_schema = _types_schema(schema, out.warnings) if schema is not None else []
    icons = [n for n in members if n.startswith("icons/")]
    if icons:
        out.warnings.append(
            f"El fichero trae {len(icons)} iconos; no se instalan (los tipos nuevos los "
            "instala un administrador como plugin)."
        )
    out.evidences = _evidences(members)
    return out


def _link(
    raw: Any, i: int, refs: set[str], prov: dict[str, Any], missing: list[str], out: ParsedGraph
) -> None:
    if not isinstance(raw, dict):
        out.skipped.append(Skipped(i, f"Enlace {i}: no es un objeto"))
        return
    s, t = str(raw.get("source_id")), str(raw.get("target_id"))
    if s not in refs or t not in refs:
        gone = s if s not in refs else t
        out.skipped.append(Skipped(i, f"Enlace {i}: extremo inexistente {gone!r}"))
        return
    props = raw.get("properties")
    out.links.append(
        ParsedLink(
            source=s,
            target=t,
            label=str(raw.get("label") or ""),
            direction=str(raw.get("direction") or "forward"),
            style=str(raw.get("style") or "solid"),
            thickness=int(raw.get("thickness") or 1),
            color=raw["color"] if isinstance(raw.get("color"), str) else None,
            properties=props if isinstance(props, dict) else {},
            count=max(int(raw.get("count") or 1), 1),
            manual=bool(raw.get("manual", True)),
            provenance=_records(raw, prov, missing),
        )
    )
