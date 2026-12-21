"""Analizador descendente de las expresiones de las machines y su forma canónica (`render`).

Gramática (F5-PLAN §1.3):

    expr := or            or  := and ("or" and)*        and := not ("and" not)*
    not  := "not" not | cmp                             cmp := term (op term)?
    term := literal | path | list | "(" expr ")"        list := "[" literal ("," literal)* "]"

Antes de bajar un nivel por `(` o `not` se comprueba el tope de anidamiento (32): el analizador
nunca recursa más allá. `matches` solo acepta un texto literal a la derecha y se compila aquí,
una vez, con RE2 (`catalog_regex`).
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import NoReturn

from rastro_sdk.catalog_regex import CatalogRegex, RegexUnsupported, compile_catalog_regex
from rastro_sdk.machines.expr_lex import (
    MAX_PATTERN_COST,
    ExprError,
    Literal,
    Token,
    pattern_cost,
    tokenize,
)

MAX_DEPTH = 32
MAX_LIST = 64
MAX_PATTERN = 512

PATHS = frozenset({"value", "entity.type", "entity.bookmark", "entity.ip_scope"})
_PROPS = "properties."


@dataclass(frozen=True, slots=True)
class Lit:
    value: Literal
    pos: int = field(default=0, compare=False)


@dataclass(frozen=True, slots=True)
class Path:
    name: str
    pos: int = field(default=0, compare=False)


@dataclass(frozen=True, slots=True)
class ListLit:
    items: tuple[Literal, ...]
    pos: int = field(default=0, compare=False)


@dataclass(frozen=True, slots=True)
class Cmp:
    op: str
    left: "Expr"
    right: "Expr"
    pos: int = field(default=0, compare=False)
    regex: CatalogRegex | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True, slots=True)
class Not:
    operand: "Expr"
    pos: int = field(default=0, compare=False)


@dataclass(frozen=True, slots=True)
class And:
    operands: tuple["Expr", ...]
    pos: int = field(default=0, compare=False)


@dataclass(frozen=True, slots=True)
class Or:
    operands: tuple["Expr", ...]
    pos: int = field(default=0, compare=False)


Expr = Lit | Path | ListLit | Cmp | Not | And | Or


def parse(text: str) -> Expr:
    """Árbol de `text`. Lanza `ExprError(code, pos, message)` y nada más."""
    return _Parser(tokenize(text)).run()


class _Parser:
    def __init__(self, toks: list[Token]) -> None:
        self.toks = toks
        self.i = 0
        self.depth = 0
        self.regex_cost = 0

    @property
    def tok(self) -> Token:
        return self.toks[self.i]

    def run(self) -> Expr:
        node = self._or()
        if self.tok.kind != "eof":
            self._fail("un operador, «and», «or» o el final")
        return node

    def _fail(self, expected: str, code: str = "expr_syntax") -> NoReturn:
        tok = self.tok
        raise ExprError(code, tok.pos, f"Se esperaba {expected} y se encontró {_describe(tok)}")

    def _enter(self, pos: int) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise ExprError("expr_too_deep", pos, f"La expresión anida más de {MAX_DEPTH} niveles")

    def _chain(self, word: str) -> Expr:
        sub = self._and if word == "or" else self._not
        first = sub()
        operands = [first]
        while self.tok.kind == "kw" and self.tok.value == word:
            self.i += 1
            operands.append(sub())
        if len(operands) == 1:
            return first
        pos = first.pos
        return Or(tuple(operands), pos) if word == "or" else And(tuple(operands), pos)

    def _or(self) -> Expr:
        return self._chain("or")

    def _and(self) -> Expr:
        return self._chain("and")

    def _not(self) -> Expr:
        tok = self.tok
        if tok.kind == "kw" and tok.value == "not":
            self._enter(tok.pos)
            self.i += 1
            node = Not(self._not(), tok.pos)
            self.depth -= 1
            return node
        return self._cmp()

    def _cmp(self) -> Expr:
        left = self._term()
        tok = self.tok
        if tok.kind != "op":
            return left
        self.i += 1
        right = self._term()
        op = str(tok.value)
        if op != "matches":
            return Cmp(op, left, right, tok.pos)
        return Cmp(op, left, right, tok.pos, self._regex(right))

    def _term(self) -> Expr:
        tok = self.tok
        if tok.kind in ("str", "num", "lit"):
            self.i += 1
            return Lit(tok.value, tok.pos)
        if tok.kind == "word":
            self.i += 1
            return _path(str(tok.value), tok.pos)
        if tok.kind == "[":
            return self._list()
        if tok.kind == "(":
            self._enter(tok.pos)
            self.i += 1
            node = self._or()
            if self.tok.kind != ")":
                self._fail("«)»")
            self.i += 1
            self.depth -= 1
            return node
        self._fail("un valor")

    def _list(self) -> ListLit:
        start = self.tok.pos
        items: list[Literal] = []
        while True:
            self.i += 1  # `[` o `,`
            tok = self.tok
            if tok.kind in ("word", "[", "(", "op", "kw"):
                self._fail("un literal (una lista solo admite literales)", "expr_list_item")
            if tok.kind not in ("str", "num", "lit"):
                self._fail("un literal")
            if len(items) == MAX_LIST:
                raise ExprError(
                    "expr_list_too_long", tok.pos, f"La lista pasa de {MAX_LIST} elementos"
                )
            items.append(tok.value)
            self.i += 1
            if self.tok.kind == "]":
                self.i += 1
                return ListLit(tuple(items), start)
            if self.tok.kind != ",":
                self._fail("«,» o «]»")

    def _regex(self, right: Expr) -> CatalogRegex:
        pos = right.pos
        if not isinstance(right, Lit) or not isinstance(right.value, str):
            raise ExprError("expr_matches_literal", pos, "«matches» solo admite un texto literal")
        pattern = right.value
        if len(pattern) > MAX_PATTERN:
            raise ExprError("regex_too_long", pos, f"El patrón pasa de {MAX_PATTERN} caracteres")
        self.regex_cost += pattern_cost(pattern)
        if self.regex_cost > MAX_PATTERN_COST:
            raise ExprError(
                "regex_too_complex",
                pos,
                "Patrón demasiado complejo: acota las repeticiones (`{n}`) y las clases",
            )
        try:
            return compile_catalog_regex(pattern)
        except RegexUnsupported as exc:
            raise ExprError("regex_unsupported", pos, f"Patrón no admitido: {exc}") from None
        except ValueError as exc:
            raise ExprError("regex_invalid", pos, f"Patrón no válido: {exc}") from None


def _path(name: str, pos: int) -> Path:
    if name in PATHS or (name.startswith(_PROPS) and "." not in name[len(_PROPS) :]):
        return Path(name, pos)
    raise ExprError(
        "expr_unknown_path",
        pos,
        f"Ruta desconocida «{_clip(name)}»: usa value, entity.type, entity.bookmark,"
        " entity.ip_scope o properties.<nombre>",
    )


def _describe(tok: Token) -> str:
    if tok.kind == "eof":
        return "el final de la expresión"
    if tok.kind == "str":
        return "un texto"
    if tok.kind == "num":
        return "un número"
    if tok.kind in ("word", "op", "kw"):
        return f"«{tok.value}»"
    if tok.kind == "lit":
        return f"«{render(Lit(tok.value))}»"
    return f"«{tok.kind}»"


# --- forma canónica -------------------------------------------------------------------------


def render(node: Expr) -> str:
    """Texto canónico de un árbol: `parse(render(n)) == n` para todo árbol de `parse` cuyo texto
    canónico quepa en los topes (los espacios y los escapes pueden alargarlo)."""
    if isinstance(node, Lit):
        return _literal(node.value)
    if isinstance(node, Path):
        return node.name
    if isinstance(node, ListLit):
        return "[" + ", ".join(_literal(v) for v in node.items) + "]"
    if isinstance(node, Cmp):
        return f"{_wrap(node.left, *_BOOL)} {node.op} {_wrap(node.right, *_BOOL)}"
    if isinstance(node, Not):
        return "not " + _wrap(node.operand, And, Or)
    if isinstance(node, And):
        return " and ".join(_wrap(n, And, Or) for n in node.operands)
    return " or ".join(_wrap(n, Or) for n in node.operands)


_BOOL = (Cmp, Not, And, Or)


def _wrap(node: Expr, *compound: type) -> str:
    text = render(node)
    return f"({text})" if isinstance(node, compound) else text


def _literal(value: Literal) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"
    if isinstance(value, int):
        return str(value)
    text = format(Decimal(repr(value)), "f")
    return text if "." in text else text + ".0"


def _clip(text: str, limit: int = 40) -> str:
    """El mensaje de error se pinta en la web y puede ir a logs: no repite la entrada entera."""
    return text if len(text) <= limit else text[:limit] + "…"
