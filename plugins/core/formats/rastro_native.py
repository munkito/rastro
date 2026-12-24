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
from rastro_sdk.safe_yaml import SafeYamlError, safe_load

from ._common import check_cap, dumps, gunzip_bounded, plain, put, sha256_hex, to_float

GRAPH_FORMAT = "rastro-graph"
MANIFEST_FORMAT = "rastro"
VERSION = 1
MAX_GRAPH_JSON = 64 * 1024 * 1024  # json.loads cuesta ~5x en memoria; el worker tiene 1 GB
_EVIDENCE = re.compile(r"^evidences/([0-9a-f]{64})\.gz$")
MAX_MANIFEST_JSON = 8 * 1024 * 1024
MAX_SCHEMA_YAML = 1024 * 1024  # PyYAML: un nodo y dos marcas por escalar
MAX_GRAPH_CONTAINERS = 2_000_000  # `[` y `{`: un `[]` de 3 bytes cuesta ~60 B
MAX_PROVENANCE_BYTES = 16 * 1024 * 1024  # JSON de las referencias de procedencia, una a una
MAX_PROVENANCE_PER_OBJECT = 100  # referencias por entidad o enlace
MAX_PROVENANCE_TOTAL = 100_000  # referencias en toda la importación


# --- Exportar --------------------------------------------------------------------------------


class _NoAliasDumper(yaml.SafeDumper):
    """Sin anclas ni alias: al importar se rechazan (escaneo de F8, F27)."""

    def ignore_aliases(self, data: Any) -> bool:
        return True


def _icon_name(path: str) -> str:
    clean = path.lstrip("/")
    if ".." in clean.split("/") or "\\" in clean:
        raise ValueError(f"ruta de icono no válida: {path!r}")
    return f"icons/{clean}"


def _with_prov_ids(obj: dict[str, Any], prov: dict[str, Any]) -> dict[str, Any]:
    """El motor guarda en cada objeto los registros enteros; el fichero, solo sus ids."""
    ids: list[str] = []
    for item in obj.get("provenance") or []:
        if isinstance(item, dict):
            pid = str(item.get("id", ""))
            if pid:
                prov.setdefault(pid, item)
        else:
            pid = str(item)
        ids.append(pid)
    return {**obj, "provenance": ids}


@exporter(
    id="core.rastro",
    display_name="Rastro (.rastro)",
    extension=".rastro",
    media_type="application/zip",
)
def write(graph: ExportGraph) -> bytes:
    members: dict[str, bytes] = {}
    prov = {str(k): plain(v) for k, v in graph.provenance.items()}
    entities = [_with_prov_ids(e, prov) for e in plain(list(graph.entities))]
    links = [_with_prov_ids(ln, prov) for ln in plain(list(graph.links))]
    members["graph.json"] = dumps(
        {
            "format": GRAPH_FORMAT,
            "version": VERSION,
            "graph": {"name": graph.name, "case": graph.case_name},
            "entities": entities,
            "links": links,
            "provenance": prov,
        }
    )
    types = sorted((plain(t) for t in graph.types.values()), key=lambda t: str(t.get("id", "")))
    members["entities-schema.yaml"] = yaml.dump(
        types, Dumper=_NoAliasDumper, allow_unicode=True, sort_keys=True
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


def _bounded(body: bytes, limit: int, what: str) -> bytes:
    if len(body) > limit:
        raise FormatError("member_too_large", f"{what} es demasiado grande")
    return body


def _check_version(doc: Any, fmt: str, what: str) -> None:
    if not isinstance(doc, dict) or doc.get("format") != fmt:
        raise FormatError("not_rastro", f"{what} no tiene el formato {fmt!r}")
    ver = doc.get("version")
    if ver != VERSION or isinstance(ver, bool):
        raise FormatError("unsupported_version", f"{what}: versión {ver!r} no soportada")


def _verified_members(data: bytes) -> dict[str, bytes]:
    z = open_zip(data, DEFAULT_LIMITS)
    names = z.names()
    if "manifest.json" not in names:
        raise FormatError("manifest_missing", "Falta manifest.json")
    manifest = _json(
        _bounded(z.read("manifest.json"), MAX_MANIFEST_JSON, "manifest.json"), "manifest.json"
    )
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


def _entity(raw: Any, prov: "_Refs", row: int) -> ParsedEntity:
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
        provenance=prov.records(raw),
        row=row,
    )


def _num(v: Any) -> float | None:
    return to_float(v)


class _Refs:
    """Registros de procedencia del fichero, sin repetir y con tope por objeto y en total."""

    def __init__(self, table: dict[str, Any]) -> None:
        self.table = table
        self.missing = 0
        self.dropped = 0
        self.left = MAX_PROVENANCE_TOTAL
        self.bytes_left = MAX_PROVENANCE_BYTES
        self._sizes: dict[str, int] = {}

    def records(self, raw: dict[str, Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in raw.get("provenance") or []:
            inline = item if isinstance(item, dict) else None
            pid = str(inline.get("id", "")) if inline is not None else str(item)
            if pid in seen:
                continue
            seen.add(pid)
            rec = self.table.get(pid)
            if not isinstance(rec, dict):
                rec = inline
            if not isinstance(rec, dict):
                self.missing += 1
            elif not self._take(pid, rec, len(out)):
                self.dropped += 1
            else:
                out.append(rec)
        return out

    def _take(self, pid: str, rec: dict[str, Any], have: int) -> bool:
        if have >= MAX_PROVENANCE_PER_OBJECT or self.left <= 0:
            return False
        size = self._size(pid, rec)
        if size > self.bytes_left:
            return False
        self.left -= 1
        self.bytes_left -= size
        return True

    def _size(self, pid: str, rec: dict[str, Any]) -> int:
        """Bytes que costará cada referencia al guardarse (JSON con `\\uXXXX`, el peor caso)."""
        if pid not in self._sizes:
            self._sizes[pid] = len(json.dumps(rec, default=str))
        return self._sizes[pid]

    def warnings(self) -> list[str]:
        out = []
        if self.missing:
            out.append(f"{self.missing} referencias a procedencia sin registro; se ignoran.")
        if self.dropped:
            out.append(f"{self.dropped} referencias a procedencia pasan del tope; se ignoran.")
        return out


def _types_schema(body: bytes, warnings: list[str]) -> list[dict[str, Any]]:
    _bounded(body, MAX_SCHEMA_YAML, "entities-schema.yaml")
    try:  # sin alias (una bomba de alias se expandiría aquí y en el worker) ni claves repetidas
        doc = safe_load(body.decode("utf-8"))
    except (SafeYamlError, UnicodeDecodeError):
        doc = None
    if not isinstance(doc, list) or not all(isinstance(t, dict) for t in doc):
        warnings.append("entities-schema.yaml no es una lista de tipos; se ignora.")
        return []
    return doc


def _evidences(members: dict[str, bytes]) -> dict[str, bytes]:
    """Un solo presupuesto con el resto de miembros: lo ya leído del ZIP cuenta."""
    out: dict[str, bytes] = {}
    spent = sum(len(b) for b in members.values())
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
    raw_graph = _bounded(members["graph.json"], MAX_GRAPH_JSON, "graph.json")
    if raw_graph.count(b"[") + raw_graph.count(b"{") > MAX_GRAPH_CONTAINERS:
        raise FormatError("member_too_large", "graph.json tiene demasiados objetos anidados")
    doc = _json(raw_graph, "graph.json")
    _check_version(doc, GRAPH_FORMAT, "graph.json")
    for key, limit, what in (
        ("entities", formats.MAX_PARSED_ENTITIES, "entidades"),
        ("links", formats.MAX_PARSED_LINKS, "enlaces"),
    ):
        items = doc.get(key)
        check_cap(len(items) if isinstance(items, list) else 0, limit, what)
    out = ParsedGraph()
    table = doc.get("provenance")
    prov = _Refs(table if isinstance(table, dict) else {})
    seen: set[str] = set()
    for i, raw in enumerate(doc.get("entities") or [], 1):
        try:
            ent = _entity(raw, prov, i)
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
            _link(raw, i, seen, prov, out)
        except (ValueError, TypeError) as exc:
            out.skipped.append(Skipped(i, f"Enlace {i}: {exc}"))
    out.warnings.extend(prov.warnings())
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


def _link(raw: Any, i: int, refs: set[str], prov: _Refs, out: ParsedGraph) -> None:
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
            provenance=prov.records(raw),
        )
    )
