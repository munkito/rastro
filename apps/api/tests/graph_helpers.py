"""Utilidades de las pruebas del núcleo del grafo (sin BD)."""

import itertools
import uuid
from typing import Any

from rastro_api.core.catalog import load_catalog_service
from rastro_api.core.graph.model import Entity, Link
from rastro_api.core.graph.normalize import normalize
from rastro_api.core.graph.typeinfo import type_info

CAT = load_catalog_service()
T0 = "2026-12-17T10:00:00.000000+00:00"
T1 = "2026-12-17T11:00:00.000000+00:00"

_counter = itertools.count(1)


def seq_id(prefix: str = "e") -> str:
    """Ids deterministas con forma de UUID (para comparar resultados entre ejecuciones)."""
    return str(uuid.UUID(int=next(_counter) + (0 if prefix == "e" else 1 << 64)))


def make_entity(type_id: str, value: str, **over: Any) -> Entity:
    info = type_info(CAT, type_id)
    assert info is not None, type_id
    norm = normalize(info.normalizer, value)
    props = dict(over.pop("properties", {}))
    props[info.value_property] = norm
    entity: Entity = {
        "id": over.pop("id", None) or seq_id(),
        "type_id": type_id,
        "value": value,
        "value_norm": norm,
        "properties": props,
        "display_overrides": {},
        "weight": 0,
        "bookmark": None,
        "note": "",
        "overlays": [],
        "pinned": False,
        "x": 0.0,
        "y": 0.0,
        "created_by": "ana",
        "created_at": T0,
        "updated_at": T0,
        "provenance": [],
    }
    entity.update(over)
    return entity


def make_link(source: Entity | str, target: Entity | str, label: str = "", **over: Any) -> Link:
    link: Link = {
        "id": over.pop("id", None) or seq_id("l"),
        "source_id": source if isinstance(source, str) else source["id"],
        "target_id": target if isinstance(target, str) else target["id"],
        "label": label,
        "properties": {},
        "direction": "forward",
        "style": "solid",
        "thickness": 1,
        "color": None,
        "count": 1,
        "manual": True,
        "provenance": [],
    }
    link.update(over)
    return link


def prov(n: int) -> dict[str, Any]:
    return {"id": str(uuid.UUID(int=n)), "transform_id": f"core.t.{n}", "source_name": "x"}
