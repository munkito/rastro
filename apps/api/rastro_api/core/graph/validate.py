"""Validación de valores y propiedades de una entidad contra su tipo del catálogo."""

import json
import math
import re
from datetime import date, datetime
from typing import Any

from rastro_api.core.graph.model import (
    MAX_DISPLAY_OVERRIDES_BYTES,
    MAX_PROPERTIES,
    MAX_PROPERTIES_BYTES,
    MAX_VALUE_CHARS,
)
from rastro_api.core.graph.normalize import normalize
from rastro_api.core.graph.typeinfo import PropDef, TypeInfo

PROP_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")  # con fullmatch: `$` aceptaría un "\n" final


class Problem(Exception):
    """Operación inválida. `loc` es relativo a la operación; el motor le pone `["ops", i]`."""

    def __init__(self, loc: tuple[str | int, ...], msg: str, kind: str) -> None:
        super().__init__(msg)
        self.loc = loc
        self.msg = msg
        self.kind = kind

    def under(self, *prefix: str | int) -> "Problem":
        return Problem((*prefix, *self.loc), self.msg, self.kind)


def check_value(info: TypeInfo, value: str) -> str:
    """Devuelve `value_norm`. El valor debe tener 1 a 2.048 caracteres y, ya normalizado, cumplir
    la validación de la propiedad de valor del tipo (así un IDN pasa como punycode)."""
    if not value.strip() or len(value) > MAX_VALUE_CHARS:
        raise Problem(("value",), "El valor debe tener entre 1 y 2048 caracteres", "invalid_value")
    norm = normalize(info.normalizer, value)
    if not norm:
        raise Problem(("value",), "El valor no es válido para el tipo", "invalid_value")
    prop = info.props.get(info.value_property)
    if prop and prop.validation and not prop.validation.search(norm):
        raise Problem(("value",), "El valor no es válido para el tipo", "invalid_value")
    return norm


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _type_ok(prop: PropDef, v: Any) -> bool:
    kind = prop.type
    if kind == "int":
        return _is_int(v)
    if kind == "float":
        return (_is_int(v) or isinstance(v, float)) and math.isfinite(v)
    if kind == "bool":
        return isinstance(v, bool)
    if kind == "string[]":
        return isinstance(v, list) and all(isinstance(i, str) for i in v)
    if kind == "int[]":
        return isinstance(v, list) and all(_is_int(i) for i in v)
    if kind == "json":
        return True
    if not isinstance(v, str):
        return False
    try:
        if kind == "date":
            date.fromisoformat(v)
        elif kind == "datetime":
            datetime.fromisoformat(v)
    except ValueError:
        return False
    return True


def check_properties(info: TypeInfo, props: dict[str, Any], value_norm: str) -> dict[str, Any]:
    """Propiedades válidas para el tipo, con la de valor igual a `value_norm`.

    Las que el tipo no define se admiten (son `loose`). Un `null` borra la propiedad.
    """
    out = {k: v for k, v in props.items() if v is not None}
    out[info.value_property] = value_norm
    if len(out) > MAX_PROPERTIES:
        raise Problem(("properties",), "Demasiadas propiedades", "too_many_properties")
    for name, v in out.items():
        if not isinstance(name, str) or not PROP_NAME.fullmatch(name):
            raise Problem(("properties",), "Nombre de propiedad no válido", "invalid_property")
        prop = info.props.get(name)
        if prop is None or name == info.value_property:
            continue
        if not _type_ok(prop, v):
            raise Problem(("properties", name), f"Se esperaba {prop.type}", "invalid_property")
        if prop.validation and isinstance(v, str) and not prop.validation.search(v):
            raise Problem(("properties", name), "No cumple la validación", "invalid_property")
    if len(json.dumps(out, ensure_ascii=False)) > MAX_PROPERTIES_BYTES:
        raise Problem(("properties",), "Las propiedades ocupan demasiado", "too_large")
    return out


def json_bytes(value: Any) -> int:
    """Tamaño en bytes UTF-8 de `value` en JSON (lo que ocupa al servirlo)."""
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def check_bytes(value: Any, limit: int, field: str) -> None:
    if json_bytes(value) > limit:
        raise Problem(("payload",), f"{field} ocupa demasiado", "too_large")


def check_entity_size(new: dict[str, Any], old: dict[str, Any] | None) -> None:
    """`display_overrides` con tope en bytes; solo se mide si cambió (un `move` no lo paga)."""
    overrides = new.get("display_overrides")
    if overrides and (old is None or overrides is not old.get("display_overrides")):
        check_bytes(overrides, MAX_DISPLAY_OVERRIDES_BYTES, "display_overrides")


def check_link_size(new: dict[str, Any], old: dict[str, Any] | None) -> None:
    """Las propiedades de un enlace, con el mismo tope que las de una entidad."""
    props = new.get("properties")
    if props and (old is None or props is not old.get("properties")):
        check_bytes(props, MAX_PROPERTIES_BYTES, "properties")
