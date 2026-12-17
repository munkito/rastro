"""Vista compacta de un tipo del catálogo para la fusión y la validación (con caché)."""

import re
from dataclasses import dataclass
from typing import Protocol

from rastro_api.core.graph.model import UNKNOWN_ID


class CatalogLike(Protocol):
    """Lo que el núcleo del grafo necesita del catálogo (lo cumple `CatalogService`)."""

    version: str

    def get(self, type_id: str) -> dict[str, object] | None: ...

    def is_ancestor(self, ancestor_id: str, type_id: str) -> bool: ...


@dataclass(frozen=True)
class PropDef:
    name: str
    type: str
    matching: str
    validation: re.Pattern[str] | None


@dataclass(frozen=True)
class TypeInfo:
    id: str
    value_property: str
    normalizer: str
    props: dict[str, PropDef]

    def matching(self, name: str) -> str:
        """Una propiedad que el tipo no define es `loose`."""
        prop = self.props.get(name)
        return prop.matching if prop else "loose"


_CACHE: dict[tuple[str, str], TypeInfo | None] = {}


def compile_validation(pattern: str) -> re.Pattern[str]:
    """Compila una `validation` del catálogo con `$` = fin del texto, como en JSON Schema y en
    JavaScript. En Python, `$` también acepta un `\\n` final: se cambia por `\\Z` cada `$` que no
    esté escapado ni dentro de una clase `[...]`."""
    out: list[str] = []
    i, in_class = 0, False
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\":
            out.append(pattern[i : i + 2])
            i += 2
            continue
        if in_class:
            in_class = ch != "]" or out[-1] in ("[", "[^")
        elif ch == "[":
            in_class = True
            if pattern[i + 1 : i + 2] == "^":
                out.append("[^")
                i += 2
                continue
        elif ch == "$":
            ch = "\\Z"
        out.append(ch)
        i += 1
    return re.compile("".join(out))


def type_info(catalog: CatalogLike, type_id: str) -> TypeInfo | None:
    key = (catalog.version, type_id)
    if key not in _CACHE:
        data = catalog.get(type_id)
        info = None
        if data is not None:
            props: dict[str, PropDef] = {}
            for raw in data["properties"]:  # type: ignore[attr-defined]
                pattern = raw.get("validation")
                props[raw["name"]] = PropDef(
                    name=raw["name"],
                    type=raw["type"],
                    matching=raw.get("matching", "loose"),
                    validation=compile_validation(pattern) if pattern else None,
                )
            info = TypeInfo(
                id=type_id,
                value_property=str(data["value_property"]),
                normalizer=str(data["normalizer"]),
                props=props,
            )
        _CACHE[key] = info
    return _CACHE[key]


def same_lineage(catalog: CatalogLike, a: str, b: str) -> bool:
    """Tipos iguales o uno antepasado del otro, sin contar `rastro.Unknown` (F1.md §4, regla 1)."""
    if a == b:
        return True
    if UNKNOWN_ID in (a, b):
        return False
    return catalog.is_ancestor(a, b) or catalog.is_ancestor(b, a)


def most_specific(catalog: CatalogLike, a: str, b: str) -> str:
    """De dos tipos de la misma línea, el descendiente (regla 3)."""
    return b if catalog.is_ancestor(a, b) else a
