"""Procedencia que trae un fichero importado: se valida antes de llegar a la BD (hallazgo F14).

Un registro mal formado (UUID o fecha que no lo son, tipos erróneos, NUL) haría fallar la
inserción ya con los datos escritos. Aquí se normaliza y, si no hay forma, se descarta.
"""

import uuid
from datetime import UTC
from typing import Any

from rastro_api.core.graph.model import parse_ts, ts

MAX_PARAMS_REPR = 64 * 1024


def _has_nul(value: Any) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(_has_nul(k) or _has_nul(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_nul(v) for v in value)
    return False


def _text(value: Any, limit: int, *, required: bool = False) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or "\x00" in value or (required and not value):
        raise ValueError("texto no válido")
    return value[:limit]


def _uuid(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("uuid no válido")
    return str(uuid.UUID(value))


def _when(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("fecha no válida")
    when = parse_ts(value)
    return ts(when if when.tzinfo else when.replace(tzinfo=UTC))


def clean_record(rec: dict[str, Any]) -> dict[str, Any] | None:
    """El registro con tipos y longitudes que admite `provenance`, o None si no se puede salvar."""
    params = rec.get("parameters")
    if not isinstance(params, dict) or _has_nul(params) or len(repr(params)) > MAX_PARAMS_REPR:
        params = {}
    try:
        return {
            "transform_id": _text(rec["transform_id"], 200, required=True),
            "transform_version": _text(rec["transform_version"], 50, required=True),
            "run_id": _uuid(rec["run_id"]),
            "input_entity_id": _uuid(rec["input_entity_id"]),
            "parameters": params,
            "executed_by": _text(rec["executed_by"], 64, required=True),
            "executed_at": _when(rec["executed_at"]),
            "source_name": _text(rec["source_name"], 200, required=True),
            "source_url": _text(rec["source_url"], 2048),
            "raw_response_sha256": _text(rec["raw_response_sha256"], 64),
            "raw_response_ref": _text(rec["raw_response_ref"], 2048),
            "attribution": _text(rec.get("attribution"), 500),  # F6b-1 D5 (opcional)
        }
    except (ValueError, TypeError, KeyError, OverflowError):
        return None
