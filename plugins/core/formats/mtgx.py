"""Importar `.mtgx`: ZIP con GraphML cuyos nodos y enlaces llevan entidades con tipo y propiedades.

La tabla `mtgx_types.yaml` da la equivalencia de cada tipo de origen; lo que no esté entra como
`rastro.Unknown` con todas sus propiedades y `tipo_origen`.
"""

from functools import cache
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import Element

import yaml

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
from rastro_sdk.safe_io import FormatError, open_zip, parse_xml

from ._common import check_cap, to_int

NS = "http://maltego.paterva.com/xml/mtgx"
UNKNOWN = "rastro.Unknown"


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
    for prop in el.iter(f"{{{NS}}}Property"):
        name = prop.get("name")
        val = prop.find(f"{{{NS}}}Value")
        if name and val is not None and (val.text or "") != "":
            out[name] = _typed(val.text or "", prop.get("type", "string"))
    return out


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
                    ent = el.find(f".//{{{NS}}}MaltegoEntity")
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
                    link = el.find(f".//{{{NS}}}MaltegoLink")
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


@parse.preview
def preview(src: ImportSource) -> Preview:
    found: dict[str, int] = {}
    for _ref, _row, stype, _props in _Scan(src.data).nodes:
        found[stype] = found.get(stype, 0) + 1
    return Preview(
        types_found=found,
        suggested={"types": {t: _resolve(t, {}) for t in found}},
    )
