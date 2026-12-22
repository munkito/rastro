"""Texto seguro para Postgres, JSON y Redis (F6 seg. F40, F46).

Un transform (o un servidor remoto, o la web que se investiga) puede producir cadenas con
sustitutos UTF-16 sueltos (`\\ud800`): Python los admite en `str`, pero ni asyncpg ni el `jsonb`
de Postgres ni Redis los aceptan, y el job se quedaba en 'running'. Aquí se sustituyen por U+FFFD
antes de que lleguen a la base de datos.
"""

import re
from dataclasses import replace
from typing import Any

from rastro_sdk import OutEntity

_SURROGATE = re.compile("[\ud800-\udfff]")
_MAX_DEPTH = 32


def clean_text(text: str) -> str:
    """`text` sin sustitutos sueltos (cada uno pasa a U+FFFD)."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return _SURROGATE.sub("�", text)
    return text


def clean_obj(obj: Any, depth: int = 0) -> Any:
    """Copia de `obj` con todas las cadenas (también las claves) limpias."""
    if isinstance(obj, str):
        return clean_text(obj)
    if depth > _MAX_DEPTH:
        return obj
    if isinstance(obj, dict):
        return {clean_obj(k, depth + 1): clean_obj(v, depth + 1) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return type(obj)(clean_obj(v, depth + 1) for v in obj)
    return obj


def clean_result(r: OutEntity) -> OutEntity:
    """El mismo resultado con sus textos limpios."""
    return replace(
        r,
        value=clean_text(r.value),
        properties=clean_obj(r.properties),
        link_label=clean_obj(r.link_label),
        link_properties=clean_obj(r.link_properties),
        link_color=clean_obj(r.link_color),
        note=clean_obj(r.note),
        bookmark=clean_obj(r.bookmark),
        attribution=clean_text(r.attribution) if isinstance(r.attribution, str) else "",
    )
