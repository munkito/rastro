"""Forma de entidades y enlaces en memoria (la de docs/api/F1.md §2) y límites del grafo.

Entidades y enlaces son diccionarios listos para JSON (ids y fechas como texto). Se tratan como
inmutables: un cambio crea un diccionario nuevo, así los `before` de los `effects` no cambian.
"""

from datetime import UTC, datetime
from typing import Any

from rastro_sdk.machines.model import BOOKMARK_COLORS

Entity = dict[str, Any]
Link = dict[str, Any]
Effect = dict[str, Any]

UNKNOWN_ID = "rastro.Unknown"

MAX_ENTITIES_PER_GRAPH = 100_000
MAX_LINKS_PER_GRAPH = 200_000
MAX_OPS_PER_REQUEST = 5_000
MAX_ITEMS_PER_OP = 5_000
MAX_MOVE_POSITIONS = 50_000
MAX_DELETE_IDS = 50_000
OPS_MAX_BODY_BYTES = 5 * 1024 * 1024

MAX_VALUE_CHARS = 2_048
MAX_NOTE_CHARS = 100_000
MAX_OVERLAYS = 8
MAX_LABEL_CHARS = 200
MAX_PROPERTIES = 100
MAX_PROPERTIES_BYTES = 64 * 1024  # también las de un enlace (en bytes UTF-8 del JSON)
# Solo ajustes de presentación: con tope en bytes para que el estado del grafo no crezca sin
# límite (auditoría de seguridad, F8).
MAX_DISPLAY_OVERRIDES_BYTES = 16 * 1024
MAX_COORD = 1e9
MAX_PROVENANCE_PER_OBJECT = 1_000  # registros por entidad o enlace (como el esquema de restore)

# los mismos colores que valida el contrato de machine (paso `bookmark`)
BOOKMARKS = BOOKMARK_COLORS
DIRECTIONS = ("forward", "reverse", "both", "none")
STYLES = ("solid", "dashed", "dotted")
OVERLAY_KINDS = ("color", "text", "image")
OVERLAY_POSITIONS = ("n", "ne", "e", "se", "s", "sw", "w", "nw", "center")
NOTE_SEPARATOR = "\n\n---\n"

ENTITY_FIELDS = (
    "id",
    "type_id",
    "value",
    "value_norm",
    "properties",
    "display_overrides",
    "weight",
    "bookmark",
    "note",
    "overlays",
    "pinned",
    "x",
    "y",
    "created_by",
    "created_at",
    "updated_at",
    "provenance",
)
LINK_FIELDS = (
    "id",
    "source_id",
    "target_id",
    "label",
    "properties",
    "direction",
    "style",
    "thickness",
    "color",
    "count",
    "manual",
    "provenance",
)


def ts(moment: datetime) -> str:
    """Fecha en UTC con microsegundos y formato fijo (igual en `effects` y en `GET /state`)."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f+00:00")


def parse_ts(text: str) -> datetime:
    return datetime.fromisoformat(text)


def link_key(link: Link) -> tuple[str, str, str]:
    """Identidad lógica de un enlace: no puede haber dos con el mismo origen, destino y etiqueta."""
    return (link["source_id"], link["target_id"], link["label"])
