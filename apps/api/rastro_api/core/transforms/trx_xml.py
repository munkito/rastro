"""Formato de cable TRX: construir la petición y leer la respuesta (F6 · E4).

Compatibilidad de protocolo (los nombres de elemento son los del formato TRX). La petición se
escribe con `xml.etree`; la respuesta, que viene de un servidor ajeno, **solo** se lee con
`defusedxml` (sin DTD, sin entidades, sin referencias externas), después de comprobar el tamaño
(5 MiB) y antes de recorrerla se comprueba la profundidad (32 niveles). Así no pasan bombas de
entidades, entidades externas, documentos enormes ni anidados sin fin.
"""

import json
import xml.etree.ElementTree as ET  # solo para construir: leer va por defusedxml
from dataclasses import dataclass, field
from typing import Any

import defusedxml.ElementTree as SafeET
from defusedxml import DefusedXmlException

MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_DEPTH = 32
# Tope de `<` de la respuesta (cada elemento pone 2 o más): 500.000 son unos 250.000 elementos, el
# triple de lo que ocupan 10.000 entidades con sus campos. Se cuenta antes de parsear: defusedxml
# usa el parser de Python y 5 MiB de `<a/>` (1,3 M de elementos) son segundos de CPU (F44).
MAX_XML_TAGS = 500_000
MAX_ENTITIES = 10_000
MAX_MESSAGES = 500
MAX_FIELDS = 100
MAX_TEXT_CHARS = 2000
LINK_LABEL_FIELD = "link#maltego.link.label"
# MessageType de un UIMessage → nivel de `ctx.log`. FatalError hace fallar el job.
MESSAGE_LEVELS = {"Inform": "info", "PartialError": "warning", "Debug": "debug"}
FATAL = "FatalError"


class TrxError(Exception):
    """Respuesta TRX no válida o error del servidor TRX. El texto es el error visible del job."""


class TrxServerError(TrxError):
    """El servidor TRX respondió con un mensaje de excepción (su texto, recortado)."""


@dataclass
class TrxEntity:
    type: str
    value: str
    weight: int | None = None
    fields: dict[str, str] = field(default_factory=dict)
    link_label: str = ""


@dataclass
class TrxResponse:
    entities: list[TrxEntity] = field(default_factory=list)
    messages: list[tuple[str, str]] = field(default_factory=list)  # (MessageType, texto)
    dropped: int = 0  # entidades mal formadas


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if isinstance(value, int | float):
        return str(value)
    return json.dumps(value, ensure_ascii=False, default=str)


def build_request(
    *,
    trx_type: str,
    value: str,
    fields: dict[str, Any],
    settings: dict[str, Any],
    limit: int,
    weight: int = 100,
) -> bytes:
    """`MaltegoMessage` > `MaltegoTransformRequestMessage` con una entidad, límites y ajustes."""
    root = ET.Element("MaltegoMessage")
    req = ET.SubElement(root, "MaltegoTransformRequestMessage")
    entities = ET.SubElement(req, "Entities")
    entity = ET.SubElement(entities, "Entity", Type=trx_type)
    ET.SubElement(entity, "Value").text = value
    ET.SubElement(entity, "Weight").text = str(weight)
    extra = ET.SubElement(entity, "AdditionalFields")
    for name, v in fields.items():
        ET.SubElement(extra, "Field", Name=str(name), DisplayName=str(name)).text = _text(v)
    ET.SubElement(req, "Limits", SoftLimit=str(limit), HardLimit=str(limit))
    tf = ET.SubElement(req, "TransformFields")
    for name, v in settings.items():
        ET.SubElement(tf, "Field", Name=str(name)).text = _text(v)
    return bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))


def _check_depth(root: ET.Element) -> None:
    stack = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > MAX_DEPTH:
            raise TrxError(f"la respuesta TRX anida más de {MAX_DEPTH} niveles")
        stack.extend((child, depth + 1) for child in node)


def _parse_xml(body: bytes) -> ET.Element:
    if len(body) > MAX_RESPONSE_BYTES:
        raise TrxError("la respuesta del servidor TRX pasa de 5 MiB")
    if not body.strip():
        raise TrxError("respuesta TRX vacía")
    if body.count(b"<") > MAX_XML_TAGS:
        raise TrxError("la respuesta del servidor TRX tiene demasiados elementos")
    try:
        root: ET.Element = SafeET.fromstring(
            body, forbid_dtd=True, forbid_entities=True, forbid_external=True
        )
    except DefusedXmlException:
        raise TrxError("respuesta TRX rechazada: lleva DTD o entidades") from None
    except (ET.ParseError, ValueError, RecursionError):
        raise TrxError("respuesta TRX no válida (XML mal formado)") from None
    _check_depth(root)
    return root


def _clean(text: str | None, limit: int = MAX_TEXT_CHARS) -> str:
    return (text or "").strip()[:limit]


def _entity(node: ET.Element) -> TrxEntity | None:
    kind = _clean(node.get("Type"), 200)
    value = (node.findtext("Value") or "").strip()
    if not kind or not value:
        return None
    weight_text = _clean(node.findtext("Weight"), 20)
    weight = int(weight_text) if weight_text.lstrip("-").isdigit() else None
    out = TrxEntity(kind, value, weight)
    extra = node.find("AdditionalFields")
    for f in [] if extra is None else extra.findall("Field")[:MAX_FIELDS]:
        name = _clean(f.get("Name"), 64)
        if not name:
            continue
        text = (f.text or "").strip()
        if name == LINK_LABEL_FIELD:
            out.link_label = text[:200]
        elif not name.startswith("link#"):
            out.fields[name] = text[:MAX_TEXT_CHARS]
    return out


def parse_response(body: bytes) -> TrxResponse:
    """Lee `MaltegoTransformResponseMessage`. `TrxError` si no vale o es un mensaje de excepción.

    `DisplayInformation`, `IconURL` y demás elementos de presentación se ignoran."""
    root = _parse_xml(body)
    if root.tag != "MaltegoMessage":
        raise TrxError("respuesta TRX no válida (no es un mensaje TRX)")
    exc = root.find("MaltegoTransformExceptionMessage")
    if exc is not None:
        texts = [_clean(e.text, 500) for e in exc.iter("Exception") if _clean(e.text)]
        raise TrxServerError(texts[0] if texts else "el servidor TRX devolvió una excepción")
    msg = root.find("MaltegoTransformResponseMessage")
    if msg is None:
        raise TrxError("respuesta TRX no válida (falta la respuesta del transform)")
    out = TrxResponse()
    entities = msg.find("Entities")
    for node in [] if entities is None else entities.findall("Entity")[:MAX_ENTITIES]:
        parsed = _entity(node)
        if parsed is None:
            out.dropped += 1
        else:
            out.entities.append(parsed)
    ui = msg.find("UIMessages")
    for m in [] if ui is None else ui.findall("UIMessage")[:MAX_MESSAGES]:
        text = _clean(m.text)
        if text:
            out.messages.append((_clean(m.get("MessageType"), 40) or "Inform", text))
    return out
