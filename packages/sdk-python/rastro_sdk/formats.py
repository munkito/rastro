"""Contrato de los formatos de importación y exportación (F4a-PLAN §1.1, ADR 0010).

Un formato es una función **pura y síncrona** de un plugin: no hace red ni toca la base de datos.

- `@importer`: `parse(src: ImportSource) -> ParsedGraph`. Si `needs_mapping`, también
  `preview` (vista previa para el asistente), que se registra con `@<importador>.preview`.
- `@exporter`: `write(graph: ExportGraph) -> bytes`.

El núcleo hace lo demás: permisos, topes, tipos desconocidos (`rastro.Unknown`), validación
y fusión.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

ID_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
EXT_RE = re.compile(r"^\.[a-z0-9]+(\.[a-z0-9]+)?$")
MEDIA_RE = re.compile(r"^[a-z]+/[a-z0-9.+-]+$")


class FormatSpecError(ValueError):
    """Especificación de formato inválida. El mensaje nombra el campo."""


# Tope de lo que un importador saca de un fichero: lo mismo que admite una importación (la API
# vuelve a comprobarlo contra lo que le queda al grafo). Un importador que pueda multiplicar
# elementos (una celda, una entidad) para al pasarlo, en vez de llenar la memoria antes.
MAX_PARSED_ENTITIES = 100_000
MAX_PARSED_LINKS = 200_000


@dataclass(frozen=True)
class ImportSource:
    data: bytes
    filename: str
    mapping: Mapping[str, Any] | None = None  # lo que confirmó el asistente
    options: Mapping[str, Any] = field(default_factory=dict)


@dataclass
class ParsedEntity:
    ref: str  # id local del fichero; solo sirve para unir enlaces
    type_id: str
    value: str
    properties: dict[str, Any] = field(default_factory=dict)
    x: float | None = None
    y: float | None = None
    note: str = ""
    weight: int = 0
    bookmark: str | None = None  # red, orange, yellow, green, blue o purple
    display_overrides: dict[str, Any] | None = None
    overlays: list[dict[str, Any]] | None = None
    pinned: bool = False
    provenance: list[dict[str, Any]] = field(default_factory=list)
    row: int | None = None  # fila o elemento del fichero (desde 1), para avisar de lo que se salta


@dataclass
class ParsedLink:
    source: str
    target: str
    label: str = ""
    direction: str = "forward"
    style: str = "solid"
    thickness: int = 1
    color: str | None = None
    properties: dict[str, Any] = field(default_factory=dict)
    count: int = 1
    manual: bool = True
    provenance: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Skipped:
    row: int  # fila o elemento del fichero, desde 1
    reason: str


@dataclass
class ParsedGraph:
    entities: list[ParsedEntity] = field(default_factory=list)
    links: list[ParsedLink] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)
    evidences: dict[str, bytes] = field(default_factory=dict)  # sha256 -> cuerpo
    types_schema: list[dict[str, Any]] = field(default_factory=list)  # tipos que trae el fichero


@dataclass
class Preview:
    columns: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    sheets: list[str] = field(default_factory=list)
    sheet: str | None = None
    total_rows: int | None = None  # None si no se ha leído entero
    types_found: dict[str, int] = field(default_factory=dict)  # tipo del fichero -> nº de entidades
    suggested: dict[str, Any] = field(default_factory=dict)  # mapeo propuesto


@dataclass(frozen=True)
class ExportGraph:
    """El grafo como lo da la API (`GET .../state`), más lo que el exportador pueda necesitar."""

    name: str
    case_name: str
    entities: Sequence[Mapping[str, Any]]
    links: Sequence[Mapping[str, Any]]
    provenance: Mapping[str, Mapping[str, Any]]  # id -> registro
    types: Mapping[str, Mapping[str, Any]]  # tipo usado -> su definición del catálogo
    icons: Mapping[str, bytes] = field(default_factory=dict)  # ruta -> SVG, solo tipos no core
    evidences: Mapping[str, bytes] | None = None  # sha256 -> cuerpo, solo con la casilla
    meta: Mapping[str, Any] = field(default_factory=dict)  # versión de Rastro, fecha…


ParseFunc = Callable[[ImportSource], ParsedGraph]
PreviewFunc = Callable[[ImportSource], Preview]
WriteFunc = Callable[[ExportGraph], bytes]


@dataclass
class ImporterSpec:
    id: str
    display_name: str
    extensions: tuple[str, ...]
    needs_mapping: bool
    parse: ParseFunc = field(repr=False)
    preview_func: PreviewFunc | None = field(default=None, repr=False)

    def preview(self, func: PreviewFunc) -> PreviewFunc:
        """Decorador: registra la vista previa del asistente."""
        self.preview_func = func
        return func


@dataclass(frozen=True)
class ExporterSpec:
    id: str
    display_name: str
    extension: str
    media_type: str
    write: WriteFunc = field(repr=False)


def _fail(name: str, msg: str) -> FormatSpecError:
    return FormatSpecError(f"{name}: {msg}")


def _check_id(id: str) -> None:
    if not ID_RE.fullmatch(id):
        raise _fail("id", f"{id!r} no sigue paquete.formato en minúsculas")


def _check_ext(ext: str) -> None:
    if not EXT_RE.fullmatch(ext):
        raise _fail("extension", f"{ext!r} debe ser como .csv o .tar.gz, en minúsculas")


def importer(
    *, id: str, display_name: str, extensions: Sequence[str], needs_mapping: bool = False
) -> Callable[[ParseFunc], ImporterSpec]:
    _check_id(id)
    if isinstance(extensions, str) or not extensions:
        raise _fail("extensions", "hace falta una lista con al menos una extensión")
    for ext in extensions:
        _check_ext(ext)
    if not display_name:
        raise _fail("display_name", "es obligatorio")

    def wrap(func: ParseFunc) -> ImporterSpec:
        return ImporterSpec(id, display_name, tuple(extensions), needs_mapping, func)

    return wrap


def exporter(
    *, id: str, display_name: str, extension: str, media_type: str
) -> Callable[[WriteFunc], ExporterSpec]:
    _check_id(id)
    _check_ext(extension)
    if not MEDIA_RE.fullmatch(media_type):
        raise _fail("media_type", f"{media_type!r} no es un tipo MIME")
    if not display_name:
        raise _fail("display_name", "es obligatorio")

    def wrap(func: WriteFunc) -> ExporterSpec:
        return ExporterSpec(id, display_name, extension, media_type, func)

    return wrap
