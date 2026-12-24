"""GraphML: exporta un grafo dirigido e importa el GraphML genérico de Gephi y yEd."""

import io
import json
import re
from typing import Any
from xml.etree import ElementTree as ET  # solo tipos: leer va por safe_io.parse_xml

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
from rastro_sdk.safe_io import FormatError, parse_xml

from ._common import bounded_iter, check_cap, json_container, to_float, to_int

NS = "http://graphml.graphdrawing.org/xmlns"
YNS = "http://www.yworks.com/xml/graphml"
_CTRL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
NODE_KEYS = (
    ("type", "string"),
    ("value", "string"),
    ("label", "string"),
    ("x", "double"),
    ("y", "double"),
    ("note", "string"),
    ("weight", "int"),
    ("bookmark", "string"),
)
EDGE_KEYS = (("label", "string"), ("count", "int"))


# --- Exportar --------------------------------------------------------------------------------


def _kind(values: list[Any]) -> str:
    vals = [v for v in values if v is not None]
    if vals and all(isinstance(v, bool) for v in vals):
        return "boolean"
    if vals and all(isinstance(v, int | float) and not isinstance(v, bool) for v in vals):
        return "double"
    return "string"


def _text(value: Any, kind: str) -> str:
    if kind == "boolean":
        return "true" if value else "false"
    if kind == "double":
        return repr(float(value))
    if isinstance(value, str):
        return _CTRL.sub("", value)
    return _CTRL.sub("", json.dumps(value, ensure_ascii=False, sort_keys=True))


def _attr(value: str) -> str:
    """Un atributo escapado como lo hacía ElementTree (también \\r, \\n y \\t)."""
    value = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    value = value.replace('"', "&quot;").replace("\r", "&#13;").replace("\n", "&#10;")
    return value.replace("\t", "&#09;")


def _cdata(value: str) -> str:
    # XML convierte un retorno de carro suelto en salto de línea al leer: va como referencia
    value = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return value.replace("\r", "&#13;")


def _open(tag: str, attrs: dict[str, str]) -> str:
    return "<" + tag + "".join(f' {k}="{_attr(v)}"' for k, v in attrs.items())


class _Out:
    """Escribe el XML sobre la marcha, con la sangría de `ET.indent`. Antes se construía un
    ElementTree entero: un objeto por dato, ~28 veces el estado que mide el tope de la
    exportación (pasada dirigida del escaneo de F8). Ahora lo extra es del orden del fichero."""

    def __init__(self) -> None:
        self.buf = io.BytesIO()

    def put(self, text: str) -> None:
        self.buf.write(text.encode("utf-8"))

    def element(self, level: int, tag: str, attrs: dict[str, str], data: list[str]) -> None:
        pad = "\n" + "  " * level
        if not data:
            self.put(f"{pad}{_open(tag, attrs)} />")
            return
        self.put(f"{pad}{_open(tag, attrs)}>{''.join(data)}{pad}</{tag}>")


def _declare(
    out: _Out,
    scope: str,
    prefix: str,
    fixed: tuple[tuple[str, str], ...],
    props: dict[str, str],
) -> dict[str, str]:
    """Declara las claves y devuelve nombre de atributo -> id de clave."""
    ids: dict[str, str] = {}
    for i, (name, kind) in enumerate([*fixed, *((f"p:{n}", k) for n, k in props.items())]):
        ids[name] = f"{prefix}{i}"
        attrs = {"id": ids[name], "for": scope, "attr.name": _CTRL.sub("", name), "attr.type": kind}
        out.element(1, "key", attrs, [])
    return ids


def _prop_kinds(items: list[Any]) -> dict[str, str]:
    seen: dict[str, list[Any]] = {}
    for it in items:
        for k, v in (it.get("properties") or {}).items():
            seen.setdefault(str(k), []).append(v)
    return {k: _kind(seen[k]) for k in sorted(seen)}


def _add(data: list[str], key: str, value: Any, kind: str) -> None:
    if value is None:
        return
    text = _cdata(_text(value, kind))
    head = _open("data", {"key": key})
    data.append(f"\n{'  ' * 3}{head}>{text}</data>" if text else f"\n{'  ' * 3}{head} />")


@exporter(
    id="core.graphml",
    display_name="GraphML (.graphml)",
    extension=".graphml",
    media_type="application/graphml+xml",
)
def write(graph: ExportGraph) -> bytes:
    ents, ids = list(graph.entities), {e["id"] for e in graph.entities}
    links = [ln for ln in graph.links if ln["source_id"] in ids and ln["target_id"] in ids]
    nprops, eprops = _prop_kinds(ents), _prop_kinds(links)
    out = _Out()
    out.put(f"<?xml version='1.0' encoding='utf-8'?>\n<graphml xmlns=\"{NS}\">")
    nk = _declare(out, "node", "n", NODE_KEYS, nprops)
    ek = _declare(out, "edge", "e", EDGE_KEYS, eprops)
    g_attrs = {"id": "G", "edgedefault": "directed"}
    if not ents:  # sin nodos no hay enlaces: <graph ... />
        out.element(1, "graph", g_attrs, [])
        out.put("\n</graphml>")
        return out.buf.getvalue()
    out.put("\n  " + _open("graph", g_attrs) + ">")
    kinds = dict(NODE_KEYS)
    for e in ents:
        data: list[str] = []
        flat = {
            "type": e["type_id"],
            "value": e["value"],
            "label": e["value"],
            "x": e.get("x"),
            "y": e.get("y"),
            "note": e.get("note") or None,
            "weight": e.get("weight"),
            "bookmark": e.get("bookmark"),
        }
        for name, val in flat.items():
            _add(data, nk[name], val, kinds[name])
        for name, val in (e.get("properties") or {}).items():
            _add(data, nk[f"p:{name}"], val, nprops[str(name)])
        out.element(2, "node", {"id": str(e["id"])}, data)
    for ln in links:
        data = []
        _add(data, ek["label"], ln.get("label") or None, "string")
        _add(data, ek["count"], ln.get("count"), "int")
        for name, val in (ln.get("properties") or {}).items():
            _add(data, ek[f"p:{name}"], val, eprops[str(name)])
        attrs = {
            "id": str(ln["id"]),
            "source": str(ln["source_id"]),
            "target": str(ln["target_id"]),
        }
        out.element(2, "edge", attrs, data)
    out.put("\n  </graph>\n</graphml>")
    return out.buf.getvalue()


# --- Importar --------------------------------------------------------------------------------


def _local(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _convert(text: str, kind: str, prefixed: bool) -> Any:
    try:
        if kind in ("int", "long"):
            return to_int(text)
        if kind in ("double", "float"):
            f = float(text)
            return int(f) if prefixed and f.is_integer() else f
        if kind == "boolean":
            return text.strip().lower() in ("true", "1")
    except ValueError:
        return text
    return json_container(text) if prefixed else text


def _read_data(
    el: ET.Element, keys: dict[str, tuple[str, str]]
) -> tuple[dict[str, Any], dict[str, str]]:
    """Datos con nombre (convertidos) y lo que traen los gráficos de yEd."""
    named: dict[str, Any] = {}
    ymeta: dict[str, str] = {}
    for d in el:
        if _local(d.tag) != "data":
            continue
        name, kind = keys.get(d.get("key", ""), ("", "string"))
        raw = d.text or ""
        # el texto se conserva tal cual (un tabulador inicial es parte del valor); solo los
        # números y booleanos se recortan, y lo que es solo espacio (gráficos de yEd) no cuenta
        text = raw if kind == "string" else raw.strip()
        if name and raw.strip():
            named[name] = (text, kind)
        for sub in bounded_iter(d):
            tag = _local(sub.tag)
            if tag == "Geometry":
                ymeta.update({k: sub.get(k, "") for k in ("x", "y")})
            elif tag in ("NodeLabel", "EdgeLabel") and (sub.text or "").strip():
                ymeta.setdefault(tag, sub.text.strip())  # type: ignore[union-attr]
    return named, ymeta


def _props(named: dict[str, Any], skip: set[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, (text, kind) in named.items():
        if name in skip:
            continue
        prefixed = name.startswith("p:")
        out[name[2:] if prefixed else name] = _convert(text, kind, prefixed)
    return out


def _opt_float(v: str | None) -> float | None:
    try:
        return to_float(v)
    except ValueError:
        return None


def _node(el: ET.Element, keys: dict[str, tuple[str, str]], row: int) -> ParsedEntity:
    named, y = _read_data(el, keys)
    nid = el.get("id", f"n{row}")
    used = next((k for k in ("value", "label", "name") if k in named), None)
    value = named[used][0] if used else y.get("NodeLabel") or nid
    skip = {"type", "x", "y", "note", "weight", "bookmark"} | ({used} if used else set())
    if "label" in named and named["label"][0] == value:
        skip.add("label")
    get = lambda k: named[k][0] if k in named else None  # noqa: E731
    try:
        weight = to_int(get("weight"))
    except ValueError:
        weight = 0
    return ParsedEntity(
        ref=nid,
        type_id=get("type") or "rastro.Phrase",
        value=value,
        properties=_props(named, skip),
        x=_opt_float(get("x") or y.get("x")),
        y=_opt_float(get("y") or y.get("y")),
        note=get("note") or "",
        weight=weight,
        bookmark=get("bookmark"),
        row=row,
    )


def _edge(el: ET.Element, keys: dict[str, tuple[str, str]], default_dir: str) -> ParsedLink:
    named, y = _read_data(el, keys)
    try:
        count = max(to_int(named["count"][0], 1), 1) if "count" in named else 1
    except ValueError:
        count = 1
    undirected = el.get("directed") == "false" or (
        el.get("directed") is None and default_dir == "undirected"
    )
    return ParsedLink(
        source=el.get("source", ""),
        target=el.get("target", ""),
        label=(named["label"][0] if "label" in named else y.get("EdgeLabel", "")),
        direction="none" if undirected else "forward",
        count=count,
        properties=_props(named, {"label", "count"}),
    )


@importer(id="core.graphml", display_name="GraphML (.graphml)", extensions=[".graphml"])
def parse(src: ImportSource) -> ParsedGraph:
    root = parse_xml(src.data)
    if _local(root.tag) != "graphml":
        raise FormatError("not_graphml", "No es un GraphML (falta el elemento raíz graphml)")
    keys: dict[str, tuple[str, str]] = {}
    for k in root.iter():
        if _local(k.tag) == "key" and k.get("attr.name"):
            keys[k.get("id", "")] = (k.get("attr.name", ""), k.get("attr.type", "string"))
    out = ParsedGraph()
    default_dir = next(
        (g.get("edgedefault", "directed") for g in root.iter() if _local(g.tag) == "graph"),
        "directed",
    )
    edges: list[ET.Element] = []
    seen_ids: set[str] = set()
    for el in root.iter():
        tag = _local(el.tag)
        if tag == "node":
            check_cap(len(out.entities) + len(out.skipped), formats.MAX_PARSED_ENTITIES, "nodos")
            ent = _node(el, keys, len(out.entities) + len(out.skipped) + 1)
            if ent.ref in seen_ids:
                out.skipped.append(
                    Skipped(ent.row, f"Nodo {ent.row}: id repetido {ent.ref[:80]!r}")
                )
            else:
                seen_ids.add(ent.ref)
                out.entities.append(ent)
        elif tag == "edge":
            check_cap(len(edges), formats.MAX_PARSED_LINKS, "enlaces")
            edges.append(el)
    refs = {e.ref for e in out.entities}
    for i, el in enumerate(edges, 1):
        link = _edge(el, keys, default_dir)
        if link.source in refs and link.target in refs:
            out.links.append(link)
        else:
            out.skipped.append(Skipped(i, f"Enlace {i}: extremo inexistente"))
    return out
