"""Validación y resolución de tipos de entidad crudos (YAML) a un `Catalog`."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rastro_sdk.catalog import CATEGORIES, UNKNOWN_ID, Catalog, ResolvedType
from rastro_sdk.catalog_regex import CatalogRegex, RegexUnsupported, compile_catalog_regex
from rastro_sdk.errors import CatalogError
from rastro_sdk.schemas import schema_problems
from rastro_sdk.svg import svg_problems

# Construcciones de `re` de Python que JavaScript no entiende: los patrones deben ser portables.
_NON_PORTABLE = re.compile(r"\(\?P|\(\?[imsx]|\\A|\\Z|\(\?<[a-z]*>|\*\+|\+\+|\?\+")


# Profundidad máxima de herencia (antepasados de un tipo). El árbol del núcleo no pasa de 4; un
# tope evita que una cadena larga reparta n²/2 antepasados al construir el catálogo (F21).
MAX_INHERITANCE_DEPTH = 16


@dataclass(frozen=True)
class RawType:
    data: dict[str, Any]
    package_id: str
    package_dir: Path
    source: str  # fichero de origen, para los mensajes


def _compile(pattern: str, where: str, problems: list[str]) -> CatalogRegex | None:
    """Portable a JavaScript (la web usa los mismos patrones) y evaluable con RE2, que es lineal:
    un paquete no puede colgar la API con un patrón de retroceso catastrófico (CWE-1333)."""
    if _NON_PORTABLE.search(pattern):
        problems.append(f"{where}: la expresión usa sintaxis que JavaScript no entiende")
        return None
    try:
        return compile_catalog_regex(pattern)
    except RegexUnsupported as exc:
        problems.append(f"{where}: {exc}")
    except ValueError as exc:
        problems.append(f"{where}: expresión regular inválida ({exc})")
    return None


def _chain(raw: dict[str, RawType], type_id: str, problems: list[str]) -> list[str] | None:
    """Antepasados de `type_id` (padre primero) o None si hay ciclo o `base` inexistente."""
    out: list[str] = []
    seen = {type_id}
    cur = raw[type_id].data["base"]
    while cur is not None:
        if cur in seen:
            problems.append(f"{type_id}: herencia circular ({' -> '.join([*out, cur])})")
            return None
        if cur not in raw:
            problems.append(f"{type_id}: el tipo base {cur} no existe")
            return None
        if len(out) >= MAX_INHERITANCE_DEPTH:
            problems.append(
                f"{type_id}: herencia con más de {MAX_INHERITANCE_DEPTH} niveles de profundidad"
            )
            return None
        out.append(cur)
        seen.add(cur)
        cur = raw[cur].data["base"]
    return out


def _resolve_props(
    raw: dict[str, RawType], type_id: str, ancestors: list[str]
) -> list[dict[str, Any]]:
    """Propiedades heredadas: primero las de la raíz; un hijo redefine por nombre."""
    merged: dict[str, dict[str, Any]] = {}
    for tid in [*reversed(ancestors), type_id]:
        for prop in raw[tid].data["properties"]:
            merged[prop["name"]] = {
                "name": prop["name"],
                "type": prop["type"],
                "required": prop.get("required", False),
                "matching": prop.get("matching", "loose"),
                "validation": prop.get("validation"),
            }
    return list(merged.values())


def _check_type(
    rt: RawType, props: list[dict[str, Any]], problems: list[str]
) -> CatalogRegex | None:
    d, tid = rt.data, rt.data["id"]
    names = {p["name"] for p in props}
    for key in ("value_property", "display_property"):
        if d[key] not in names:
            problems.append(f"{tid}: {key} '{d[key]}' no está en properties")
    own = [p["name"] for p in d["properties"]]
    if len(own) != len(set(own)):
        problems.append(f"{tid}: propiedades repetidas")
    validators: dict[str, CatalogRegex] = {}
    for p in props:
        if p["validation"]:
            rx = _compile(p["validation"], f"{tid}.{p['name']}.validation", problems)
            if rx:
                validators[p["name"]] = rx
    detect = None
    if d.get("regex_detect"):
        rx_text = d["regex_detect"]
        if not (rx_text.startswith("^") and rx_text.endswith("$")):
            problems.append(f"{tid}: regex_detect debe empezar por ^ y acabar en $")
        detect = _compile(rx_text, f"{tid}.regex_detect", problems)
        if detect and not detect.search(d["sample_value"]):
            problems.append(f"{tid}: sample_value no cumple regex_detect")
    vp = validators.get(d["value_property"])
    if vp and not vp.search(d["sample_value"]):
        problems.append(f"{tid}: sample_value no cumple la validación de {d['value_property']}")
    problems.extend(f"{tid}: {p}" for p in svg_problems(rt.package_dir / d["icon"]))
    return detect


def build_catalog(raw_types: list[RawType], *, strict_root: bool = True) -> Catalog:
    """Valida y resuelve. Lanza `CatalogError` con todos los problemas encontrados."""
    problems: list[str] = []
    raw: dict[str, RawType] = {}
    for rt in raw_types:
        errs = schema_problems("entity-type", rt.data)
        if errs:
            ident = rt.data.get("id", "?") if isinstance(rt.data, dict) else "?"
            problems.extend(f"{rt.source} [{ident}] {e}" for e in errs)
            continue
        tid = rt.data["id"]
        if tid in raw:
            problems.append(f"{tid}: id duplicado ({raw[tid].source} y {rt.source})")
            continue
        raw[tid] = rt
    for tid, rt in raw.items():
        if rt.data["base"] is None and tid != UNKNOWN_ID:
            problems.append(f"{tid}: solo {UNKNOWN_ID} puede tener base null")
        if rt.data["category"] not in CATEGORIES:  # defensa extra: el schema ya lo exige
            problems.append(f"{tid}: categoría inválida")
    if strict_root and raw and UNKNOWN_ID not in raw:
        problems.append(f"falta el tipo raíz {UNKNOWN_ID}")
    resolved: list[ResolvedType] = []
    priorities: dict[int, str] = {}
    for tid, rt in raw.items():
        chain = _chain(raw, tid, problems)
        if chain is None:
            continue
        props = _resolve_props(raw, tid, chain)
        detect = _check_type(rt, props, problems)
        prio = int(rt.data.get("detect_priority", 0))
        if detect is not None:
            if prio in priorities:
                problems.append(f"{tid}: detect_priority {prio} repetida con {priorities[prio]}")
            priorities[prio] = tid
        data = {
            "id": tid,
            "display_name": rt.data["display_name"],
            "display_name_en": rt.data["display_name_en"],
            "category": rt.data["category"],
            "base": rt.data["base"],
            "ancestors": chain,
            "value_property": rt.data["value_property"],
            "display_property": rt.data["display_property"],
            "normalizer": rt.data["normalizer"],
            "properties": props,
            "sample_value": rt.data["sample_value"],
            "regex_detect": rt.data.get("regex_detect"),
            "detect_priority": prio,
            "icon": tid,
        }
        resolved.append(ResolvedType(data, rt.package_id, rt.package_dir / rt.data["icon"], detect))
    if problems:
        raise CatalogError(problems)
    return Catalog(resolved)
