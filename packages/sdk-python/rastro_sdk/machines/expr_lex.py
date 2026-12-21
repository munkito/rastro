"""Tokenizador de las expresiones de las machines (`filter`, `select`).

Escrito a mano y sin dependencias: recorre el texto una vez, carácter a carácter, y para en
cuanto pasa un tope (1.000 caracteres, 256 símbolos). Cada símbolo lleva su posición (índice
del carácter, desde 0) para que la web marque el error en línea.
"""

import math
from dataclasses import dataclass

MAX_CHARS = 1_000
MAX_TOKENS = 256

_WORD_OPS = frozenset({"in", "contains", "startswith", "endswith", "matches"})
_LOGIC = frozenset({"and", "or", "not"})
_CONSTANTS: dict[str, bool | None] = {"true": True, "false": False, "null": None}
_SYMBOL_OPS = ("==", "!=", "<=", ">=", "<", ">")
_PUNCT = frozenset("()[],")
_SPACE = frozenset(" \t\r\n")
_DIGITS = frozenset("0123456789")
_IDENT_START = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_")
_IDENT = _IDENT_START | _DIGITS
_ESCAPES = frozenset("'\"\\")

Literal = str | int | float | bool | None


class ExprError(ValueError):
    """Expresión no válida. `code` es estable, `pos` el índice del carácter (desde 0) y
    `message` la explicación en español, sin la posición."""

    def __init__(self, code: str, pos: int, message: str) -> None:
        super().__init__(f"{message} (columna {pos + 1})")
        self.code = code
        self.pos = pos
        self.message = message


class ExprCostExceeded(ExprError):
    """La evaluación pasó el tope de coste: el paso falla con `expr_cost`, nunca se cuelga."""


@dataclass(frozen=True, slots=True)
class Token:
    """`kind`: `word` (ruta), `op`, `kw` (`and`, `or`, `not`), `lit` (`true`, `false`,
    `null`), `str`, `num`, una puntuación (`(`, `)`, `[`, `]`, `,`) o `eof`."""

    kind: str
    value: Literal
    pos: int


def tokenize(text: str) -> list[Token]:
    """Símbolos de `text`, terminados en `eof`. Lanza `ExprError` con el primer problema."""
    if len(text) > MAX_CHARS:
        raise ExprError("expr_too_long", MAX_CHARS, "La expresión pasa de 1.000 caracteres")
    lexer = _Lexer(text)
    toks = lexer.run()
    if len(toks) == 1:
        raise ExprError("expr_empty", 0, "La expresión está vacía")
    return toks


class _Lexer:
    def __init__(self, text: str) -> None:
        self.text = text
        self.i = 0
        self.out: list[Token] = []

    def run(self) -> list[Token]:
        text = self.text
        while True:
            while self.i < len(text) and text[self.i] in _SPACE:
                self.i += 1
            if self.i >= len(text):
                self.out.append(Token("eof", None, len(text)))
                return self.out
            if len(self.out) >= MAX_TOKENS:
                raise ExprError(
                    "expr_too_many_tokens",
                    self.i,
                    f"La expresión tiene más de {MAX_TOKENS} símbolos",
                )
            self.out.append(self._next())

    def _next(self) -> Token:
        text, start = self.text, self.i
        ch = text[start]
        if ch in _PUNCT:
            self.i += 1
            return Token(ch, None, start)
        if ch in "'\"":
            return self._string(ch)
        if ch in _DIGITS or (ch == "-" and text[start + 1 : start + 2] in _DIGITS):
            return self._number()
        if ch in _IDENT_START:
            return self._word()
        for op in _SYMBOL_OPS:
            if text.startswith(op, start):
                self.i += len(op)
                return Token("op", op, start)
        raise ExprError("expr_bad_char", start, _bad_char_message(ch))

    def _string(self, quote: str) -> Token:
        text, start = self.text, self.i
        i = start + 1
        parts: list[str] = []
        while i < len(text):
            ch = text[i]
            if ch == quote:
                self.i = i + 1
                return Token("str", "".join(parts), start)
            if ch == "\\":
                if i + 1 >= len(text):
                    break
                nxt = text[i + 1]
                # `\'`, `\"` y `\\` son escapes; otro se queda tal cual (`\d` en un patrón).
                parts.append(nxt if nxt in _ESCAPES else ch + nxt)
                i += 2
                continue
            parts.append(ch)
            i += 1
        raise ExprError("expr_unterminated", start, "Falta cerrar la cadena de texto")

    def _number(self) -> Token:
        text, start = self.text, self.i
        i = start + 1
        while i < len(text) and text[i] in _DIGITS:
            i += 1
        if text[i : i + 1] == "." and text[i + 1 : i + 2] in _DIGITS:
            i += 2
            while i < len(text) and text[i] in _DIGITS:
                i += 1
            value: int | float = float(text[start:i])
            if not math.isfinite(value):
                raise ExprError("expr_number", start, "Número fuera de rango")
        else:
            value = int(text[start:i])
        self.i = i
        return Token("num", value, start)

    def _word(self) -> Token:
        text, start = self.text, self.i
        i = start
        while True:
            while i < len(text) and text[i] in _IDENT:
                i += 1
            if text[i : i + 1] == "." and text[i + 1 : i + 2] in _IDENT_START:
                i += 1
                continue
            break
        self.i = i
        word = text[start:i]
        if word in _CONSTANTS:
            return Token("lit", _CONSTANTS[word], start)
        if word in _LOGIC:
            return Token("kw", word, start)
        if word in _WORD_OPS:
            return Token("op", word, start)
        return Token("word", word, start)


def _bad_char_message(ch: str) -> str:
    hint = {"=": "; para comparar usa «==»", "!": "; para «distinto de» usa «!=»"}.get(ch, "")
    shown = ch if ch.isprintable() and not ch.isspace() else f"U+{ord(ch):04X}"
    return f"Carácter no válido: «{shown}»{hint}"


# --- tamaño de los patrones de `matches` -----------------------------------------------------

MAX_PATTERN_COST = 2_000
_CLASS_ESCAPES = frozenset("wWsSdDpP")
_BRACE_ESCAPES = frozenset("xpP")
_REPEAT_CAP = 10_000_000


def pattern_cost(pattern: str) -> int:
    """Tamaño estimado del patrón desplegado, que acota lo que tarda RE2 en compilarlo y en
    buscar: un carácter suelto vale 1, una clase (`.`, `[...]`, `\\w`) 8, `x{n,m}` multiplica
    por `m` y `*`, `+` o `?` duplican. Es una cota alta; un patrón mal formado no falla aquí."""
    stack: list[tuple[int, int]] = []
    done, seq, last, i, n = 0, 0, 0, 0, len(pattern)
    while i < n:
        ch = pattern[i]
        if ch in "*+?":
            seq, last, i = seq + last, last * 2, i + 1
            i += pattern[i : i + 1] == "?"
            continue
        if ch == "{" and (rep := _repeat(pattern, i)) is not None:
            factor, i = rep
            seq, last = seq + last * (factor - 1), last * factor
            i += pattern[i : i + 1] == "?"
            continue
        if ch == "|":
            done, seq, last, i = done + seq, 0, 0, i + 1
            continue
        if ch == "(":
            stack.append((done, seq))
            done, seq, last, i = 0, 0, 0, _group_body(pattern, i + 1)
            continue
        atom, i = _atom(pattern, i)
        if ch == ")" and stack:
            atom = done + seq
            done, seq = stack.pop()
        seq, last = seq + atom, atom
    total = done + seq
    for outer_done, outer_seq in reversed(stack):
        total += outer_done + outer_seq
    return total


def _atom(p: str, i: int) -> tuple[int, int]:
    """Tamaño y fin del átomo que empieza en `i` (`)` vale 0: lo cierra quien llama)."""
    ch = p[i]
    if ch == "\\":
        kind = p[i + 1 : i + 2]
        end = i + 2
        if kind in _BRACE_ESCAPES and p[end : end + 1] == "{":
            close = p.find("}", end)
            end = len(p) if close < 0 else close + 1
        return (8 if kind in _CLASS_ESCAPES else 1), end
    if ch == "[":
        j = i + 1 + (p[i + 1 : i + 2] == "^")
        j += p[j : j + 1] == "]"
        while j < len(p) and p[j] != "]":
            j += 2 if p[j] == "\\" else 1
        return 8, j + 1
    if ch == ")":
        return 0, i + 1
    return (8 if ch == "." else 1), i + 1


def _group_body(p: str, i: int) -> int:
    """Salta la cabecera de un grupo (`?:`, `?i)`, `?P<nombre>`): no suma tamaño."""
    if p[i : i + 1] != "?":
        return i
    if p[i + 1 : i + 2] == "P":
        close = p.find(">", i)
        return len(p) if close < 0 else close + 1
    j = i + 1
    while j < len(p) and p[j] not in ":)":
        j += 1
    return j + (p[j : j + 1] == ":")


def _repeat(p: str, i: int) -> tuple[int, int] | None:
    """`{n}`, `{n,}`, `{,m}` o `{n,m}` en `i`: (factor, fin). `None` si no es una repetición."""
    close = p.find("}", i)
    if close < 0:
        return None
    lo, comma, hi = p[i + 1 : close].partition(",")
    if not (lo or hi) or not (lo == "" or (lo.isascii() and lo.isdigit())):
        return None
    if hi and not (hi.isascii() and hi.isdigit()):
        return None
    bound = hi or lo
    if len(bound) > 7:
        return _REPEAT_CAP, close + 1
    factor = int(bound) + (1 if comma and not hi else 0)
    return max(1, factor), close + 1
