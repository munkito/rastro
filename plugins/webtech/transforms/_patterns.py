"""Expresiones de las huellas: compiladas con RE2 y con caché (F6b-2 D5).

Las huellas son de un tercero (`enthec/webappanalyzer`): no se evalúan con `re` de Python, que
retrocede y se cuelga con `(a+)+$` (CWE-1333). RE2 es lineal en la longitud del texto y rechaza
lo que necesitaría retroceso (referencias hacia atrás, anticipaciones): esa expresión se descarta.
Además: 1.000 caracteres por expresión, 1 MiB de programa compilado y caché acotada.

Formato de Wappalyzer: `expresión\\;version:\\1\\;confidence:50`. La versión admite `\\N` (grupo
N) y la forma ternaria `\\N?si:no`. Sin distinguir mayúsculas.
"""

import functools
import re
from dataclasses import dataclass
from typing import Any

import re2

MAX_PATTERN = 1_000
MAX_VERSION = 64
CACHE_SIZE = 16_384
SEP = "\\;"
_TERNARY = re.compile(r"\\(\d)\?([^:]*):(.*)")
_GROUP = re.compile(r"\\(\d)")
_VERSION_BAD = re.compile(r"[^\w.\-+ ]")

_OPTIONS = re2.Options()
_OPTIONS.log_errors = False
_OPTIONS.case_sensitive = False
_OPTIONS.max_mem = 1 << 20


@dataclass(frozen=True)
class Pattern:
    regex: Any  # re2._Regexp (sin tipos)
    version: str
    confidence: int


@dataclass(frozen=True)
class Hit:
    version: str
    confidence: int


def _confidence(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError:
        return 100
    return min(max(value, 0), 100)


@functools.lru_cache(maxsize=CACHE_SIZE)
def compile_pattern(raw: str) -> Pattern | None:
    """La expresión con sus etiquetas, o None si RE2 no la admite o pasa de los topes."""
    regex, *tags = raw.split(SEP)
    if len(regex) > MAX_PATTERN or "\x00" in raw:
        return None
    try:
        compiled = re2.compile(regex, _OPTIONS)
    except Exception:  # re2.error y errores del binding con entradas raras
        return None
    version, confidence = "", 100
    for tag in tags[:4]:
        key, _, value = tag.partition(":")
        if key == "version":
            version = value[:200]
        elif key == "confidence":
            confidence = _confidence(value)
    return Pattern(compiled, version, confidence)


def _group(groups: tuple[Any, ...], n: int) -> str:
    if 1 <= n <= len(groups):
        value = groups[n - 1]
        return value if isinstance(value, str) else ""
    return ""


def resolve_version(template: str, groups: tuple[Any, ...]) -> str:
    """Versión a partir de la plantilla y los grupos capturados; vacía si no hay o es rara."""
    if not template:
        return ""
    if m := _TERNARY.fullmatch(template):
        template = m.group(2) if _group(groups, int(m.group(1))) else m.group(3)
    out = _GROUP.sub(lambda g: _group(groups, int(g.group(1))), template).strip()
    if not out or len(out) > MAX_VERSION or _VERSION_BAD.search(out):
        return ""
    return out


def match(raw: str, text: str) -> Hit | None:
    """Coincidencia de una expresión en `text`, con la versión y la confianza de sus etiquetas."""
    pattern = compile_pattern(raw)
    if pattern is None:
        return None
    m = pattern.regex.search(text)
    if m is None:
        return None
    groups = m.groups() if pattern.version else ()
    return Hit(resolve_version(pattern.version, groups), pattern.confidence)
