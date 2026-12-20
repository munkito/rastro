"""Expresiones regulares del catálogo (`validation` y `regex_detect`) con un motor lineal.

Los patrones vienen de paquetes que se instalan desde la web (zip o URL, quizá sin firmar), así
que no se evalúan con `re` de Python, que retrocede y se cuelga con `^(a+)+$` (CWE-1333). Se usa
RE2: tiempo lineal en la longitud del texto, sin retroceso. RE2 no admite referencias hacia atrás
ni aserciones de anticipación o retrospección; un patrón que las use se rechaza con
`RegexUnsupported`. Única excepción, porque el núcleo la usa y es segura: una anticipación de
longitud total al principio de una alternativa, `^(?=.{m,n}$)…`, que se traduce a una
comprobación de longitud antes de RE2.

`$` es el fin del texto (como en JSON Schema y en JavaScript): RE2 sin `(?m)` ya lo entiende así.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import re2

# Ningún valor del grafo pasa de 2.048 caracteres; se deja margen para lo que crece al
# normalizar (un IDN en punycode). Un texto más largo no encaja con ningún patrón del catálogo.
MAX_MATCH_CHARS = 8_192

_LENGTH_LOOKAHEAD = re.compile(r"\^\(\?=\.\{(\d{1,5})(?:(,)(\d{0,5}))?\}\$\)")

# `\s` como en JavaScript (RE2 solo entiende los espacios ASCII): la web evalúa los mismos patrones.
_JS_SPACE = (
    r"\t\n\x{0B}\f\r \x{A0}\x{1680}\x{2000}-\x{200A}"
    r"\x{2028}\x{2029}\x{202F}\x{205F}\x{3000}\x{FEFF}"
)

_OPTIONS = re2.Options()
_OPTIONS.log_errors = False  # el error ya se devuelve; que RE2 no escriba en stderr


class RegexUnsupported(ValueError):
    """Patrón válido en Python o JavaScript pero que RE2 no puede evaluar en tiempo lineal."""


@dataclass(frozen=True)
class _Branch:
    regex: Any  # re2._Regexp: la librería no trae tipos
    min_len: int = 0
    max_len: int | None = None

    def search(self, text: str) -> bool:
        if len(text) < self.min_len or (self.max_len is not None and len(text) > self.max_len):
            return False
        bounded = self.max_len is not None or self.min_len
        if bounded and "\n" in text:  # `.` de la anticipación no acepta saltos de línea
            return False
        return self.regex.search(text) is not None


@dataclass(frozen=True)
class CatalogRegex:
    """Patrón compilado. `search` devuelve `True` si encaja en algún punto del texto."""

    pattern: str
    branches: tuple[_Branch, ...]

    def search(self, text: str) -> bool:
        if len(text) > MAX_MATCH_CHARS:
            return False
        return any(b.search(text) for b in self.branches)


def _top_level_split(pattern: str) -> list[str]:
    """Alternativas de primer nivel (fuera de grupos y de clases `[...]`)."""
    parts: list[str] = []
    depth, start, i, in_class, class_start = 0, 0, 0, False, 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\":
            i += 2
            continue
        if in_class:
            in_class = ch != "]" or i == class_start
        elif ch == "[":
            in_class = True
            class_start = i + 2 if pattern[i + 1 : i + 2] == "^" else i + 1
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "|" and depth == 0:
            parts.append(pattern[start:i])
            start = i + 1
        i += 1
    parts.append(pattern[start:])
    return parts


def _js_spaces(pattern: str) -> str:
    """Cambia `\\s` y `\\S` por los espacios de JavaScript (dentro de `[...]`, solo `\\s`)."""
    out: list[str] = []
    i, in_class, class_start = 0, False, 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\":
            esc = pattern[i : i + 2]
            if esc == "\\s":
                esc = _JS_SPACE if in_class else f"[{_JS_SPACE}]"
            elif esc == "\\S" and not in_class:
                esc = f"[^{_JS_SPACE}]"
            out.append(esc)
            i += 2
            continue
        if in_class:
            in_class = ch != "]" or i == class_start
        elif ch == "[":
            in_class = True
            class_start = i + 2 if pattern[i + 1 : i + 2] == "^" else i + 1
        out.append(ch)
        i += 1
    return "".join(out)


def _re2(pattern: str) -> Any:
    try:
        return re2.compile(_js_spaces(pattern), _OPTIONS)
    except re2.error as exc:
        raise RegexUnsupported(f"RE2 no admite la expresión ({_reason(exc)})") from None


def _reason(exc: Exception) -> str:
    msg = exc.args[0] if exc.args else ""
    return msg.decode(errors="replace") if isinstance(msg, bytes) else str(msg)


def compile_catalog_regex(pattern: str) -> CatalogRegex:
    """Compila con RE2. `ValueError` si el patrón no es válido; `RegexUnsupported` si es válido
    pero necesita retroceso (referencias hacia atrás, anticipación, retrospección)."""
    try:
        re.compile(pattern)
    except re.error as exc:
        raise ValueError(str(exc)) from None
    alts = _top_level_split(pattern)
    if not any(_LENGTH_LOOKAHEAD.match(a) for a in alts):
        return CatalogRegex(pattern, (_Branch(_re2(pattern)),))
    branches: list[_Branch] = []
    for alt in alts:
        m = _LENGTH_LOOKAHEAD.match(alt)
        if m is None:
            branches.append(_Branch(_re2(alt)))
            continue
        lo = int(m.group(1))
        hi = lo if m.group(2) is None else (int(m.group(3)) if m.group(3) else None)
        branches.append(_Branch(_re2("^" + alt[m.end() :]), lo, hi))
    return CatalogRegex(pattern, tuple(branches))


def _patterns(data: Any) -> Iterable[tuple[str, Any]]:
    if not isinstance(data, dict):
        return
    tid = str(data.get("id"))
    props = data.get("properties")
    for p in props if isinstance(props, list) else []:
        if isinstance(p, dict) and p.get("validation"):
            yield f"{tid}.{p.get('name')}.validation", p["validation"]
    if data.get("regex_detect"):
        yield f"{tid}.regex_detect", data["regex_detect"]


def unsupported_patterns(data: Any) -> list[str]:
    """Dónde usa un tipo crudo (YAML) un patrón válido que RE2 no admite. Lo malformado o lo
    que no es texto se deja al JSON Schema y a `build_catalog`."""
    out: list[str] = []
    for where, pattern in _patterns(data):
        if not isinstance(pattern, str):
            continue
        try:
            compile_catalog_regex(pattern)
        except RegexUnsupported:
            out.append(where)
        except ValueError:
            pass
    return out
