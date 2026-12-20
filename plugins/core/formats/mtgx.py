"""Importar `.mtgx`: ZIP con GraphML cuyos nodos y enlaces llevan entidades con tipo y propiedades.

La tabla `mtgx_types.yaml` da la equivalencia de cada tipo de origen; lo que no esté entra como
`rastro.Unknown` con todas sus propiedades y `tipo_origen`.
"""

import io
import time
from functools import cache
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import Element, ParseError

import yaml
from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import iterparse

from rastro_sdk import formats
from rastro_sdk.formats import (
    ImportSource,
    ParsedEntity,
    ParsedGraph,
    ParsedLink,
    Preview,
    Skipped,
    importer,
)
from rastro_sdk.safe_guard import check_xml_budget
from rastro_sdk.safe_io import FormatError, Limits, open_zip, parse_xml

from ._common import bounded_iter, check_cap, to_int

NS = "http://maltego.paterva.com/xml/mtgx"
UNKNOWN = "rastro.Unknown"
# La vista previa corre dentro de la API: sin DOM, con tope de tamaño, de elementos y de tiempo.
PREVIEW_LIMITS = Limits(zip_max_total=64 * 1024 * 1024)
PREVIEW_MAX_ELEMENTS = 2_000_000
PREVIEW_MAX_DEPTH = 200
PREVIEW_DEADLINE = 20.0  # segundos; el hilo se corta solo, `wait_for` no lo pararía


@cache
def _table() -> dict[str, dict[str, str]]:
    doc = yaml.safe_load((Path(__file__).with_name("mtgx_types.yaml")).read_text("utf-8"))
    return {str(k): dict(v) for k, v in doc.items()}


def _local(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _typed(text: str, kind: str) -> Any:
    try:
        if kind in ("int", "long"):
            return to_int(text)
        if kind in ("double", "float"):
            return float(text)
        if kind == "boolean":
            return text.strip().lower() == "true"
    except ValueError:
        pass
    return text


def _properties(el: Element) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for prop in bounded_iter(el, 4):
        if prop.tag != f"{{{NS}}}Property":
            continue
        name = prop.get("name")
        val = prop.find(f"{{{NS}}}Value")
        if name and val is not None and (val.text or "") != "":
            out[name] = _typed(val.text or "", prop.get("type", "string"))
    return out


def _first(el: Element, name: str) -> Element | None:
    """La primera entidad o enlace Maltego de un nodo o arista, sin entrar en los anidados."""
    for sub in bounded_iter(el, 6):
        if sub.tag == f"{{{NS}}}{name}":
            return sub  # type: ignore[no-any-return]
    return None


class _Scan:
    """Lo que hay en todos los grafos del fichero, antes de aplicar tipos."""

    def __init__(self, data: bytes) -> None:
        z = open_zip(data)
        names = [
            n
            for n in z.names()
            if n.lower().startswith("graphs/") and n.lower().endswith(".graphml")
        ]
        if not names:
            raise FormatError("mtgx_empty", "El .mtgx no trae ningún grafo (Graphs/*.graphml)")
        self.nodes: list[tuple[str, int, str, dict[str, Any]]] = []  # ref, fila, tipo, props
        self.edges: list[tuple[int, str, str, dict[str, Any]]] = []  # fila, origen, destino, props
        for g, name in enumerate(sorted(names)):
            root = parse_xml(z.read(name))
            for el in root.iter():
                tag = _local(el.tag)
                if tag == "node":
                    check_cap(len(self.nodes), formats.MAX_PARSED_ENTITIES, "entidades")
                    ent = _first(el, "MaltegoEntity")
                    if ent is not None:
                        self.nodes.append(
                            (
                                f"g{g}:{el.get('id', '')}",
                                len(self.nodes) + 1,
                                ent.get("type", ""),
                                _properties(ent),
                            )
                        )
                elif tag == "edge":
                    check_cap(len(self.edges), formats.MAX_PARSED_LINKS, "enlaces")
                    link = _first(el, "MaltegoLink")
                    props = _properties(link) if link is not None else {}
                    self.edges.append(
                        (
                            len(self.edges) + 1,
                            f"g{g}:{el.get('source', '')}",
                            f"g{g}:{el.get('target', '')}",
                            props,
                        )
                    )


def _resolve(source_type: str, overrides: dict[str, str]) -> str:
    if source_type in overrides:
        return overrides[source_type]
    return _table().get(source_type, {}).get("rastro", UNKNOWN)


def _overrides(mapping: Any) -> dict[str, str]:
    if mapping is None:
        return {}
    types = mapping.get("types", {}) if isinstance(mapping, dict) else None
    if not isinstance(types, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and v for k, v in types.items()
    ):
        raise FormatError("bad_mapping", "Mapeo no válido: types debe ser {origen: tipo Rastro}")
    return types


@importer(id="core.mtgx", display_name="Maltego (.mtgx)", extensions=[".mtgx"], needs_mapping=True)
def parse(src: ImportSource) -> ParsedGraph:
    overrides = _overrides(src.mapping)
    scan = _Scan(src.data)
    out = ParsedGraph()
    refs: set[str] = set()
    for ref, row, stype, props in scan.nodes:
        key = _table().get(stype, {}).get("value")
        value = props.get(key) if key else None
        if value in (None, ""):
            value = next((v for v in props.values() if v != ""), None)
        if value is None:
            out.skipped.append(Skipped(row, f"Entidad {row} ({stype}): sin valor"))
            continue
        type_id = _resolve(stype, overrides)
        if type_id == UNKNOWN:
            props = {**props, "tipo_origen": stype}
        out.entities.append(
            ParsedEntity(ref=ref, type_id=type_id, value=str(value), properties=props, row=row)
        )
        refs.add(ref)
    for row, s, t, props in scan.edges:
        if s not in refs or t not in refs:
            out.skipped.append(Skipped(row, f"Enlace {row}: extremo inexistente o sin valor"))
            continue
        label_key = next((k for k in props if k == "label" or k.endswith(".label")), None)
        label = str(props.pop(label_key)) if label_key else ""
        out.links.append(ParsedLink(source=s, target=t, label=label, properties=props))
    return out


def _count_types(xml: bytes, found: dict[str, int], seen: int, deadline: float) -> int:
    """Cuenta las entidades por tipo leyendo en streaming y soltando cada elemento al cerrarlo."""
    stack: list[Element] = []
    try:
        for event, el in iterparse(io.BytesIO(xml), ("start", "end"), forbid_dtd=True):
            if event == "start":
                stack.append(el)
                seen += 1
                if len(stack) > PREVIEW_MAX_DEPTH or seen > PREVIEW_MAX_ELEMENTS:
                    raise FormatError("xml_too_big", "El grafo es demasiado grande o profundo")
                if seen % 4096 == 0 and time.monotonic() > deadline:
                    raise FormatError("preview_timeout", "El fichero tarda demasiado en leerse")
                continue
            stack.pop()
            if _local(el.tag) == "MaltegoEntity":
                kind = el.get("type", "")
                found[kind] = found.get(kind, 0) + 1
            el.clear()
            if stack:
                stack[-1].remove(el)  # el padre no guarda los ya leídos (el primero, casi siempre)
    except FormatError:
        raise
    except DefusedXmlException:
        raise FormatError("xml_forbidden", "El XML declara DTD o entidades") from None
    except ParseError as exc:
        raise FormatError("xml_invalid", f"XML mal formado ({exc})") from None
    except (ValueError, LookupError):
        raise FormatError("xml_invalid", "El XML declara una codificación no admitida") from None
    return seen


@parse.preview
def preview(src: ImportSource) -> Preview:
    deadline = time.monotonic() + PREVIEW_DEADLINE
    z = open_zip(src.data, PREVIEW_LIMITS)
    names = sorted(
        n for n in z.names() if n.lower().startswith("graphs/") and n.lower().endswith(".graphml")
    )
    if not names:
        raise FormatError("mtgx_empty", "El .mtgx no trae ningún grafo (Graphs/*.graphml)")
    found: dict[str, int] = {}
    seen = 0
    for name in names:
        xml = z.read(name)
        # atributos por etiqueta y en total, antes de que expat construya nada (F37)
        check_xml_budget(xml, max_markup=2 * PREVIEW_MAX_ELEMENTS, max_attrs=PREVIEW_MAX_ELEMENTS)
        seen = _count_types(xml, found, seen, deadline)
    return Preview(
        types_found=found,
        suggested={"types": {t: _resolve(t, {}) for t in found}},
    )
