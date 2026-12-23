"""Datos por tipo de entidad que declara un paquete (`entity_details`; F6c D1, ADR 0018).

La forma la valida el JSON Schema (`package.schema.json`). Aquí está lo que comparten el
verificador y la API: la lectura del manifiesto (`entity_facts`), la ficha que sirve la API
(`fact_payload`) y la comprobación de `neighbors.match` (`match_problem`).

`match` es una expresión regular que el navegador aplica a los primeros `MATCH_WINDOW`
caracteres del valor de cada vecina. Tiene que compilar con `re` de Python y quedarse en un
**subconjunto seguro**, que se entiende igual en Python y en JavaScript y no retrocede de forma
exponencial:

- se admiten: literales; `.`; anclas `^` y `$`; clases `[...]` y `[^...]` (con rangos y
  escapes); los escapes `\\d \\D \\w \\W \\s \\S \\b \\B \\t \\n \\r \\f \\v` y los de un
  metacarácter (`\\.`, `\\[`, `\\/`…); grupos `(...)` y `(?:...)`; alternativas `|`; y los
  cuantificadores `? * + {m} {m,} {m,n}` (también perezosos, con `?` detrás), con `m, n ≤ 512`;
- se rechazan: referencias hacia atrás (`\\1`, `\\k<x>`, `(?P=x)`), anticipación y
  retrospección (`(?=`, `(?!`, `(?<=`, `(?<!`), grupos con nombre y modificadores (`(?P<x>`,
  `(?i)`), `\\p{…}` y demás escapes, cuantificadores posesivos o dobles (`a++`, `a**`), llaves
  sin escapar fuera de un cuantificador y clases que empiezan por `]` o llevan `[` sin escapar;
- **sin cuantificadores anidados:** un grupo que se repite (`*`, `+` o `{m,n}` con `n > 1`) no
  puede llevar dentro otro cuantificador ni una alternativa (`(a+)+`, `(a|aa)+`, `(\\d{1,3})*`);
  `?` sí se aplica a cualquier grupo (`(com|net)?`);
- como mucho `MAX_VARIABLE_REPEATS` repeticiones de longitud variable (`*`, `+`, `{m,}`,
  `{m,n}` con `m < n`) en toda la expresión: con la ventana de 512 caracteres, el peor caso
  queda acotado a un polinomio de grado 3.
"""

import re
from dataclasses import dataclass
from typing import Any

from rastro_sdk.loader import Package

FORMATS = ("text", "number", "date", "bool", "url", "list")
SHOWS = ("count", "list", "exists", "min_max")
MAX_MATCH_CHARS = 200
MATCH_WINDOW = 512
MAX_VARIABLE_REPEATS = 3
# alternativas (`|`) en la expresión: una cadena `(.|..)(.|..)…` crece como 2^n (pasada de F6c)
MAX_ALTERNATIVES = 8

_CLASS_ESCAPES = frozenset("dDwWsSbBtnrfv")
_META = frozenset("\\.^$|?*+()[]{}/-")
_BRACES = re.compile(r"\{(\d+)(,(\d*))?\}")


@dataclass(frozen=True)
class EntityFact:
    """Un dato de un paquete para un tipo, tal como está en el manifiesto."""

    package: str
    type: str
    data: dict[str, Any]

    @property
    def id(self) -> str:
        return str(self.data["id"])

    @property
    def sources(self) -> list[str]:
        """Los transforms que lo traen (`from`)."""
        return [str(t) for t in self.data.get("from", [])]


def entity_facts(pkg: Package) -> list[EntityFact]:
    """Los datos del manifiesto (ya validado), en el orden en que se declaran."""
    return [
        EntityFact(pkg.id, str(entry["type"]), dict(fact))
        for entry in pkg.manifest.get("entity_details", [])
        for fact in entry["facts"]
    ]


def fact_payload(fact: EntityFact, sources: list[str] | None = None) -> dict[str, Any]:
    """La ficha de `GET /api/catalog/entity-details`. `sources` sustituye a `from` (la API
    quita los transforms apagados)."""
    d = fact.data
    out: dict[str, Any] = {
        "package": fact.package,
        "id": fact.id,
        "label": d["label"],
        "label_en": d["label_en"],
    }
    if "property" in d:
        out["property"] = list(d["property"])
    else:
        out["neighbors"] = dict(d["neighbors"])
    out["format"] = d["format"]
    out["from"] = list(fact.sources if sources is None else sources)
    return out


class UnsafeRegex(ValueError):
    """La expresión compila pero se sale del subconjunto seguro."""


class _Parser:
    def __init__(self, pattern: str) -> None:
        self.p = pattern
        self.i = 0
        self.variable = 0
        self.alternatives = 0

    def parse(self) -> None:
        self._sequence()
        if self.i != len(self.p):
            raise UnsafeRegex("paréntesis sin abrir")

    def _peek(self, n: int = 0) -> str:
        j = self.i + n
        return self.p[j] if j < len(self.p) else ""

    def _sequence(self) -> tuple[bool, bool]:
        """Hasta `)` o el final. Devuelve (lleva cuantificador, lleva alternativa)."""
        quant = alt = False
        while self.i < len(self.p) and self._peek() != ")":
            if self._peek() == "|":
                alt = True
                self.alternatives += 1
                if self.alternatives > MAX_ALTERNATIVES:
                    raise UnsafeRegex(f"más de {MAX_ALTERNATIVES} alternativas")
                self.i += 1
                continue
            inner_quant, inner_alt, group = self._atom()
            kind = self._quantifier()
            if kind == "repeat" and group and (inner_quant or inner_alt):
                raise UnsafeRegex("cuantificador anidado: un grupo que se repite lleva otro dentro")
            quant = quant or inner_quant or kind is not None
        return quant, alt

    def _atom(self) -> tuple[bool, bool, bool]:
        c = self._peek()
        if c == "(":
            if self._peek(1) == "?":
                if self._peek(2) != ":":
                    raise UnsafeRegex(
                        "grupo no admitido (anticipación, retrospección, nombre o modificador)"
                    )
                self.i += 3
            else:
                self.i += 1
            quant, alt = self._sequence()
            if self._peek() != ")":
                raise UnsafeRegex("paréntesis sin cerrar")
            self.i += 1
            return quant, alt, True
        if c == "[":
            self._class()
        elif c == "\\":
            self._escape()
        elif c in ("*", "+", "?"):
            raise UnsafeRegex("cuantificador sin nada que repetir")
        elif c in ("{", "}", "]"):
            raise UnsafeRegex(f"escapa el carácter {c!r} (\\{c})")
        else:
            self.i += 1
        return False, False, False

    def _escape(self) -> None:
        nxt = self._peek(1)
        if nxt.isdigit():
            raise UnsafeRegex("referencia hacia atrás no admitida")
        if not nxt or (nxt not in _CLASS_ESCAPES and nxt not in _META):
            raise UnsafeRegex(f"escape no admitido \\{nxt}")
        self.i += 2

    def _class(self) -> None:
        self.i += 1
        if self._peek() == "^":
            self.i += 1
        if self._peek() == "]":
            raise UnsafeRegex("una clase no puede empezar por ] sin escapar")
        while self.i < len(self.p) and self._peek() != "]":
            c = self._peek()
            if c == "\\":
                self._escape()
            elif c == "[":
                raise UnsafeRegex("escapa [ dentro de una clase")
            else:
                self.i += 1
        if self._peek() != "]":
            raise UnsafeRegex("clase sin cerrar")
        self.i += 1

    def _quantifier(self) -> str | None:
        """None, «optional» (como mucho una vez) o «repeat» (más de una)."""
        c = self._peek()
        if c in ("*", "+"):
            self.i += 1
            kind, variable = "repeat", True
        elif c == "?":
            self.i += 1
            kind, variable = "optional", False
        elif c == "{":
            m = _BRACES.match(self.p, self.i)
            if m is None:
                raise UnsafeRegex("escapa la llave { (\\{) si no es un cuantificador")
            self.i = m.end()
            lo = int(m.group(1))
            hi = None if m.group(2) and not m.group(3) else int(m.group(3) or lo)
            if lo > MATCH_WINDOW or (hi is not None and hi > MATCH_WINDOW):
                raise UnsafeRegex(f"repetición de más de {MATCH_WINDOW}")
            variable = hi is None or lo != hi
            kind = "optional" if hi is not None and hi <= 1 else "repeat"
        else:
            return None
        if self._peek() == "?":
            self.i += 1  # perezoso
        if self._peek() in ("*", "+", "{"):
            raise UnsafeRegex("cuantificador doble o posesivo")
        if variable:
            self.variable += 1
            if self.variable > MAX_VARIABLE_REPEATS:
                raise UnsafeRegex(
                    f"más de {MAX_VARIABLE_REPEATS} repeticiones de longitud variable"
                )
        return kind


def match_problem(pattern: str) -> str | None:
    """Por qué `pattern` no vale como `neighbors.match` (None: vale)."""
    if len(pattern) > MAX_MATCH_CHARS:
        return f"más de {MAX_MATCH_CHARS} caracteres"
    try:
        re.compile(pattern)
    except (re.error, OverflowError, RecursionError) as exc:
        # `{1,99999999999}` da OverflowError, no re.error; un anidamiento muy hondo, RecursionError
        return f"no compila ({exc})"
    try:
        _Parser(pattern).parse()
    except UnsafeRegex as exc:
        return f"fuera del subconjunto seguro: {exc}"
    return None
