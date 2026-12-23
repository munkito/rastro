"""Interpretación de `robots.txt` según la RFC 9309 (copia de `core/transforms/_robots.py`: un
paquete no importa a otro).

`urllib.robotparser` aplica la primera regla que casa; la RFC pide la más específica
(la de patrón más largo) y, si empatan, la que permite. Admite `*` y `$` en los patrones.
"""

from __future__ import annotations

import functools
from urllib.parse import urlsplit

# Límites contra un robots.txt hostil (F6 seg. F4, F6, F26). Decidido por Claude; revisable.
MAX_ROBOTS_CHARS = 512 * 1024  # se analiza como mucho este principio (la RFC 9309 pide ≥ 500 KiB)
MAX_RULES = 10_000  # reglas guardadas en total (cada una una sola vez, no por agente)
MAX_PATTERN = 1_024  # caracteres de un patrón; el resto se corta
MAX_AGENTS_PER_GROUP = 20  # líneas `user-agent` de un grupo
MAX_AGENT_LINES = 1_000  # líneas `user-agent` aceptadas en todo el fichero
MAX_PATH = 2_048  # caracteres de la ruta que se compara (el resto no cuenta)
MATCH_BUDGET = (
    20_000_000  # coste estimado por `allowed()`; agotado, las reglas que faltan se ignoran
)

Rule = tuple[bool, str]
Group = tuple[frozenset[str], tuple[Rule, ...]]


@functools.lru_cache(maxsize=32)
def _parse(text: str) -> tuple[Group, ...]:
    """Grupos `(agentes, reglas)` en minúsculas. Varias líneas `user-agent` seguidas forman un
    grupo; cada regla se guarda una sola vez en su grupo. Con caché: el mismo texto se analiza
    una vez aunque se consulte en cada salto de redirección."""
    groups: list[tuple[set[str], list[Rule]]] = []
    in_rules = False
    rules_total = agent_lines = 0
    for raw in text[:MAX_ROBOTS_CHARS].splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (p.strip() for p in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if in_rules or not groups:
                groups.append((set(), []))
                in_rules = False
            if agent_lines < MAX_AGENT_LINES and len(groups[-1][0]) < MAX_AGENTS_PER_GROUP:
                agent_lines += 1
                groups[-1][0].add(value.lower())
        elif key in ("allow", "disallow") and groups and groups[-1][0]:
            in_rules = True
            if value and rules_total < MAX_RULES:
                rules_total += 1
                groups[-1][1].append((key == "allow", value[:MAX_PATTERN]))
    return tuple((frozenset(a), tuple(r)) for a, r in groups if a)


def _matches(pattern: str, path: str) -> bool:
    """`*` casa cualquier tramo; `$` al final ancla al final. Sin regex."""
    anchored = pattern.endswith("$")
    parts = (pattern[:-1] if anchored else pattern).split("*")
    if not path.startswith(parts[0]):
        return False
    pos = len(parts[0])
    if len(parts) == 1:
        return not anchored or pos == len(path)
    for mid in parts[1:-1]:
        found = path.find(mid, pos)
        if found < 0:
            return False
        pos = found + len(mid)
    last = parts[-1]
    if anchored:
        return len(path) - len(last) >= pos and path.endswith(last)
    return path.find(last, pos) >= 0


def _rules_for(groups: tuple[Group, ...], agent: str) -> list[Rule] | None:
    """Reglas de los grupos que nombran a `agent` (None si ninguno lo nombra)."""
    found = [rules for agents, rules in groups if agent in agents]
    return [r for rules in found for r in rules] if found else None


def allowed(text: str, agent: str, url: str) -> bool:
    """True si `agent` puede pedir `url` según el contenido de `robots.txt`."""
    parts = urlsplit(url)
    path = ((parts.path or "/") + (f"?{parts.query}" if parts.query else ""))[:MAX_PATH]
    if path == "/robots.txt":
        return True
    groups = _parse(text)
    rules = _rules_for(groups, agent.lower())
    if rules is None:
        rules = _rules_for(groups, "*")
    if not rules:
        return True
    best: tuple[int, bool] | None = None
    budget = MATCH_BUDGET
    for allow, pattern in rules:
        # Coste en el peor caso: un patrón con `*` puede recorrer la ruta una vez por tramo.
        budget -= len(path) * len(pattern) if "*" in pattern else len(pattern)
        if budget < 0:
            break  # presupuesto agotado: las reglas que faltan no se evalúan
        if _matches(pattern, path):
            cand = (len(pattern), allow)
            if best is None or cand > best:  # más largo gana; empate, gana allow (True > False)
                best = cand
    return True if best is None else best[1]
