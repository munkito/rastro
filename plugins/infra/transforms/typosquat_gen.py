"""Permutaciones de un dominio para buscar typosquatting. Función pura, sin red.

Técnicas, en orden de probabilidad (la lista se corta en `MAX_CANDIDATES`): omisión,
transposición, homoglifos, cambio de TLD, repetición, guion, sustitución y inserción por teclas
vecinas y bit-flip. Todo sale deduplicado, en punycode, sin el propio dominio y con nombres
válidos (etiquetas ≤ 63, TLD alfabético o `xn--`). Se permuta el dominio registrable: un
subdominio (`www.`) se descarta.
"""

import re
from collections.abc import Callable, Iterator
from typing import NamedTuple

MAX_CANDIDATES = 300
MAX_LABEL = 63

# segundos niveles habituales de TLD de dos letras (co.uk, com.es…); sin lista pública de sufijos
SECOND_LEVEL = frozenset({"co", "com", "org", "net", "gov", "edu", "ac", "or", "ne", "go", "gob"})
COMMON_TLDS = (
    "com", "net", "org", "co", "io", "info", "biz", "app", "online", "xyz", "site", "shop",
    "es", "de", "fr", "it", "uk", "nl", "ru", "cn", "us", "eu", "me", "cc", "top", "cloud",
)  # fmt: skip
# Cirílico, griego y latín extendido escritos con \uXXXX para que se vean en el código.
HOMOGLYPHS = {
    "a": ("\u0430", "\u0251", "\u03b1"),
    "c": ("\u0441", "\u03f2"),
    "d": ("cl", "\u0501"),
    "e": ("\u0435", "\u0451"),
    "g": ("q", "\u0261"),
    "i": ("\u0456", "1", "l", "\u0131"),
    "j": ("\u0458",),
    "l": ("1", "i", "\u04cf"),
    "m": ("rn",),
    "n": ("\u0578",),
    "o": ("\u043e", "0", "\u03bf"),
    "p": ("\u0440", "\u03c1"),
    "s": ("\u0455", "5"),
    "u": ("\u03c5",),
    "v": ("\u03bd",),
    "w": ("vv", "\u051d"),
    "x": ("\u0445",),
    "y": ("\u0443", "\u04af"),
}  # fmt: skip
_ROWS = ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm")
_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_TLD = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")


class Candidate(NamedTuple):
    name: str  # punycode
    kind: str


def _neighbours() -> dict[str, str]:
    out: dict[str, set[str]] = {}
    for r, row in enumerate(_ROWS):
        for c, ch in enumerate(row):
            near = out.setdefault(ch, set())
            near.update(row[max(0, c - 1) : c] + row[c + 1 : c + 2])
            # filas escalonadas: arriba están las teclas c y c+1; abajo, c-1 y c
            if r > 0:
                near.update(_ROWS[r - 1][c : c + 2])
            if r + 1 < len(_ROWS):
                near.update(_ROWS[r + 1][max(0, c - 1) : c + 1])
    return {k: "".join(sorted(v)) for k, v in out.items()}


NEIGHBOURS = _neighbours()


def to_ascii(name: str) -> str | None:
    """Nombre en punycode válido, o `None` si IDNA lo rechaza o no tiene forma de dominio."""
    try:
        ascii_name = name.encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError):
        return None
    if len(ascii_name) > 253:
        return None
    labels = ascii_name.split(".")
    if len(labels) < 2 or not _TLD.fullmatch(labels[-1]):
        return None
    if not all(_LABEL.fullmatch(lb) for lb in labels[:-1]):
        return None
    return ascii_name


def split_domain(domain: str) -> tuple[str, str]:
    """(etiqueta, sufijo) del dominio registrable en Unicode. `ValueError` si no es un dominio."""
    text = domain.strip().rstrip(".").lower()
    try:
        if "xn--" in text:
            text = text.encode("ascii").decode("idna")
        ascii_name = to_ascii(text)
    except (UnicodeError, ValueError):
        raise ValueError(f"{domain!r} no es un dominio") from None
    if ascii_name is None:
        raise ValueError(f"{domain!r} no es un dominio")
    parts = text.split(".")
    k = 2 if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in SECOND_LEVEL else 1
    if len(parts) <= k:
        raise ValueError(f"{domain!r} no es un dominio registrable")
    return parts[-k - 1], ".".join(parts[-k:])


def _omission(s: str) -> Iterator[str]:
    for i in range(len(s)):
        yield s[:i] + s[i + 1 :]


def _transposition(s: str) -> Iterator[str]:
    for i in range(len(s) - 1):
        if s[i] != s[i + 1]:
            yield s[:i] + s[i + 1] + s[i] + s[i + 2 :]


def _homoglyph(s: str) -> Iterator[str]:
    for i, ch in enumerate(s):
        for repl in HOMOGLYPHS.get(ch, ()):
            yield s[:i] + repl + s[i + 1 :]


def _repetition(s: str) -> Iterator[str]:
    for i, ch in enumerate(s):
        yield s[: i + 1] + ch + s[i + 1 :]


def _hyphen(s: str) -> Iterator[str]:
    for i in range(1, len(s)):
        yield s[:i] + "-" + s[i:]


def _substitution(s: str) -> Iterator[str]:
    for i, ch in enumerate(s):
        for near in NEIGHBOURS.get(ch, ""):
            yield s[:i] + near + s[i + 1 :]


def _insertion(s: str) -> Iterator[str]:
    for i, ch in enumerate(s):
        for near in NEIGHBOURS.get(ch, ""):
            yield s[:i] + near + s[i:]
            yield s[: i + 1] + near + s[i + 1 :]


def _bitflip(s: str) -> Iterator[str]:
    for i, ch in enumerate(s):
        if ord(ch) >= 128:
            continue
        for bit in range(8):
            flipped = chr(ord(ch) ^ (1 << bit)).lower()
            if flipped != ch and re.fullmatch(r"[a-z0-9-]", flipped):
                yield s[:i] + flipped + s[i + 1 :]


LABEL_TECHNIQUES: tuple[tuple[str, Callable[[str], Iterator[str]]], ...] = (
    ("omission", _omission),
    ("transposition", _transposition),
    ("homoglyph", _homoglyph),
    ("tld", lambda s: iter(())),  # va aparte: cambia el sufijo
    ("repetition", _repetition),
    ("hyphen", _hyphen),
    ("substitution", _substitution),
    ("insertion", _insertion),
    ("bitflip", _bitflip),
)


def _variants(label: str, suffix: str) -> Iterator[tuple[str, str]]:
    for kind, fn in LABEL_TECHNIQUES:
        if kind == "tld":
            yield from ((kind, f"{label}.{t}") for t in COMMON_TLDS if t != suffix)
        else:
            yield from ((kind, f"{new}.{suffix}") for new in fn(label))


def generate(domain: str, limit: int = MAX_CANDIDATES) -> list[Candidate]:
    """Hasta `limit` (≤ 300) permutaciones, las más probables primero. `ValueError` si el
    dominio no es válido."""
    label, suffix = split_domain(domain)
    own = to_ascii(f"{label}.{suffix}")
    seen = {own}
    out: list[Candidate] = []
    for kind, name in _variants(label, suffix):
        if len(out) >= min(limit, MAX_CANDIDATES):
            break
        ascii_name = to_ascii(name)
        if ascii_name is None or ascii_name in seen:
            continue
        seen.add(ascii_name)
        out.append(Candidate(ascii_name, kind))
    return out
