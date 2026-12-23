"""Fuentes con clave de los paquetes cargados (F6b-2): para el API y el asistente de terminal."""

from typing import Any

from rastro_api.core.transforms.registry import TransformRegistry

KEYED = {"api_key", "account"}


def keyed_sources(reg: TransformRegistry) -> list[tuple[str, dict[str, Any]]]:
    """(paquete, entrada del manifiesto) de cada fuente con `auth: api_key` o `account`."""
    out = []
    for pkg, info in sorted(reg.package_info.items()):
        for raw in info.get("source_meta", {}).values():
            if raw.get("auth") in KEYED:
                out.append((pkg, raw))
    return out


def find_source(reg: TransformRegistry, source_id: str) -> tuple[str, dict[str, Any]] | None:
    """La fuente con ese id; si dos paquetes la declaran, la que tiene `key_check`."""
    found = [(p, r) for p, r in keyed_sources(reg) if r["id"] == source_id]
    return next((x for x in found if "key_check" in x[1]), found[0] if found else None)
