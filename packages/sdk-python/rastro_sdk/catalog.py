"""Catálogo resuelto de tipos de entidad: herencia, aplicabilidad y detección."""

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rastro_sdk.catalog_regex import MAX_MATCH_CHARS, CatalogRegex

UNKNOWN_ID = "rastro.Unknown"
CATEGORIES = (
    "infrastructure",
    "security",
    "personal",
    "organization",
    "location",
    "social",
    "finance",
    "device",
)


@dataclass(frozen=True)
class ResolvedType:
    """Un tipo con sus propiedades heredadas y su lista de antepasados."""

    data: dict[str, Any]  # el EntityType de F1.md, listo para serializar
    package_id: str
    icon_path: Path
    detect: CatalogRegex | None = field(default=None, compare=False)

    @property
    def id(self) -> str:
        return str(self.data["id"])

    @property
    def ancestors(self) -> list[str]:
        return list(self.data["ancestors"])


class Catalog:
    """Tipos de uno o varios paquetes, ya validados. Se crea con `build_catalog`."""

    def __init__(self, types: list[ResolvedType]) -> None:
        order = {c: i for i, c in enumerate(CATEGORIES)}
        self._types = {t.id: t for t in sorted(types, key=lambda t: order[str(t.data["category"])])}
        self._detectors = sorted(
            (t for t in self._types.values() if t.detect is not None),
            key=lambda t: (-int(t.data["detect_priority"]), t.id),
        )
        payload = [t.data for t in self._types.values()]
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        self.version = hashlib.sha256(blob.encode()).hexdigest()[:16]

    def __len__(self) -> int:
        return len(self._types)

    def __contains__(self, type_id: object) -> bool:
        return type_id in self._types

    def get(self, type_id: str) -> ResolvedType | None:
        return self._types.get(type_id)

    def count_for_package(self, package_id: str) -> int:
        return sum(1 for t in self._types.values() if t.package_id == package_id)

    def ids(self) -> list[str]:
        return list(self._types)

    def entity_types(self) -> list[dict[str, Any]]:
        """Los tipos tal como los devuelve `GET /api/catalog/entity-types`."""
        return [t.data for t in self._types.values()]

    def ancestors(self, type_id: str) -> list[str]:
        """Del padre a la raíz. Vacío para la raíz o un id desconocido."""
        t = self._types.get(type_id)
        return t.ancestors if t else []

    def is_ancestor(self, ancestor_id: str, type_id: str) -> bool:
        """`ancestor_id` es antepasado estricto de `type_id` (un tipo no lo es de sí mismo)."""
        return ancestor_id in self.ancestors(type_id)

    def descendants(self, type_id: str) -> list[str]:
        return [i for i in self._types if self.is_ancestor(type_id, i)]

    def applicable_types(self, input_type_id: str) -> list[str]:
        """Tipos a los que se aplica un transform definido sobre `input_type_id` (F1-03).

        Es el propio tipo y todos sus descendientes: un transform sobre `rastro.Unknown`
        se aplica a todo el catálogo. Un id desconocido no se aplica a nada.
        """
        if input_type_id not in self._types:
            return []
        return [input_type_id, *self.descendants(input_type_id)]

    def applies_to(self, input_type_id: str, entity_type_id: str) -> bool:
        return entity_type_id in self._types and (
            input_type_id == entity_type_id or self.is_ancestor(input_type_id, entity_type_id)
        )

    def detect(self, text: str) -> str | None:
        """Tipo detectado para un texto: gana la `detect_priority` más alta que encaje."""
        text = text.strip()
        if len(text) > MAX_MATCH_CHARS:
            return None
        for t in self._detectors:
            if t.detect is not None and t.detect.search(text):
                return t.id
        return None
