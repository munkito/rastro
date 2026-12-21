"""Carga de los JSON Schema de `packages/schema` y validación con `jsonschema`."""

import json
import os
import re
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, ValidationError, validators

SCHEMA_NAMES = ("entity-type", "package", "machine")


def _pattern(validator: Any, pattern: str, instance: Any, schema: Any) -> Any:
    """`pattern` con `fullmatch`: `$` casa antes de un `\\n` final y `search` lo dejaría pasar."""
    if validator.is_type(instance, "string") and not re.fullmatch(pattern, instance):
        yield ValidationError(f"{instance!r} does not match {pattern!r}")


# Todos los patrones de los schemas van anclados (`^…$`), así que `fullmatch` es equivalente salvo
# por el salto de línea final, que aquí se rechaza (un id con `\n` entraría en logs y claves).
_Validator = validators.extend(Draft202012Validator, {"pattern": _pattern})  # type: ignore[no-untyped-call]


def schema_dir() -> Path:
    """Carpeta de los schemas: `RASTRO_SCHEMA_DIR`, la incluida en el paquete o la del repo."""
    override = os.environ.get("RASTRO_SCHEMA_DIR")
    if override:
        return Path(override)
    bundled = Path(__file__).parent / "schema"
    if bundled.is_dir():
        return bundled
    return Path(__file__).resolve().parents[2] / "schema"


@cache
def validator(name: str) -> Draft202012Validator:
    if name not in SCHEMA_NAMES:
        raise ValueError(f"schema desconocido: {name}")
    schema = json.loads((schema_dir() / f"{name}.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return _Validator(schema)  # type: ignore[no-any-return]


def schema_problems(name: str, instance: Any) -> list[str]:
    """Errores del schema como texto `ruta: mensaje`, en orden estable."""
    out = []
    for err in sorted(validator(name).iter_errors(instance), key=lambda e: list(e.path).__repr__()):
        where = "/".join(str(p) for p in err.path) or "(raíz)"
        out.append(f"{where}: {err.message}")
    return out
