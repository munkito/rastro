"""Contrato de los informes (F4b-PLAN §1.2).

Un informe es una función **pura y síncrona** de un plugin: `write(report: ReportData) -> bytes`.
No hace red ni toca la base de datos ni el disco. El núcleo hace lo demás: permisos, base jurídica,
tope de entidades, la imagen validada y la auditoría.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from rastro_sdk.formats import EXT_RE, ID_RE, MEDIA_RE, ExportGraph

# Marca de cada página, elegida al generar (decisión del usuario, 19/12/2026)
CLASSIFICATIONS = ("none", "internal", "confidential")
LANGS = ("es", "en")
SCOPES = ("graph", "selection")
MAX_REPORT_ENTITIES = 2_000  # decisión del usuario: con más, una selección o CSV
MAX_CELL = 2_000

# lo que XML 1.0 no admite: controles, sustitutos sueltos y los no-caracteres U+FFFE/U+FFFF
_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff\ufffe\uffff]")


class ReportSpecError(ValueError):
    """Especificación o datos de informe inválidos. El mensaje nombra el campo."""


@dataclass(frozen=True)
class ReportData:
    case: Mapping[str, Any]  # name, purpose, legal_basis, review_at, owner
    graph: ExportGraph  # el grafo o la selección (lo elegido y los enlaces entre ello)
    author: str
    generated_at: str  # ISO 8601
    image_png: bytes | None = None  # ya validada y recodificada por el núcleo
    classification: str = "confidential"
    lang: str = "es"
    scope: str = "graph"
    # F6b-1 D5: fuentes distintas de las entidades del informe y su atribución, para la sección
    # final «Fuentes y atribuciones» (`[{"source": ..., "text": ...}]`; vacía: no se pinta)
    attributions: Sequence[Mapping[str, str]] = ()

    def __post_init__(self) -> None:
        for name, allowed in (
            ("classification", CLASSIFICATIONS),
            ("lang", LANGS),
            ("scope", SCOPES),
        ):
            if getattr(self, name) not in allowed:
                raise ReportSpecError(f"{name}: {getattr(self, name)!r} no es uno de {allowed}")
        for item in self.attributions:
            if not isinstance(item, Mapping) or not all(
                isinstance(item.get(k), str) for k in ("source", "text")
            ):
                raise ReportSpecError("attributions: cada una es {source, text} de texto")


WriteReport = Callable[[ReportData], bytes]


@dataclass(frozen=True)
class ReportWriterSpec:
    id: str
    display_name: str
    extension: str
    media_type: str
    write: WriteReport = field(repr=False)


def report_writer(
    *, id: str, display_name: str, extension: str, media_type: str
) -> Callable[[WriteReport], ReportWriterSpec]:
    if not ID_RE.fullmatch(id):
        raise ReportSpecError(f"id: {id!r} no sigue paquete.formato en minúsculas")
    if not EXT_RE.fullmatch(extension):
        raise ReportSpecError(f"extension: {extension!r} debe ser como .pdf, en minúsculas")
    if not MEDIA_RE.fullmatch(media_type):
        raise ReportSpecError(f"media_type: {media_type!r} no es un tipo MIME")
    if not display_name:
        raise ReportSpecError("display_name: es obligatorio")

    def wrap(func: WriteReport) -> ReportWriterSpec:
        return ReportWriterSpec(id, display_name, extension, media_type, func)

    return wrap


def clean_text(value: Any, limit: int = MAX_CELL) -> str:
    """Texto listo para un documento: sin caracteres de control (un NUL rompe el XML de un DOCX y
    Postgres no lo guarda) y recortado a `limit` con «…»."""
    if value is None:
        return ""
    text = _CONTROL.sub("", str(value))
    return text if len(text) <= limit else text[: limit - 1] + "…"
