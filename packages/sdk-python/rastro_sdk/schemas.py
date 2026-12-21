"""Carga de los JSON Schema de `packages/schema` y validación con `jsonschema`."""

import json
import os
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

SCHEMA_NAMES = ("entity-type", "package", "machine")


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
    return Draft202012Validator(schema)


def schema_problems(name: str, instance: Any) -> list[str]:
    """Errores del schema como texto `ruta: mensaje`, en orden estable."""
    out = []
    for err in sorted(validator(name).iter_errors(instance), key=lambda e: list(e.path).__repr__()):
        where = "/".join(str(p) for p in err.path) or "(raíz)"
        out.append(f"{where}: {err.message}")
    return out
