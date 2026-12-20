"""Interpretación de `robots.txt` según la RFC 9309.

`urllib.robotparser` aplica la primera regla que casa; la RFC pide la más específica
(la de patrón más largo) y, si empatan, la que permite. Admite `*` y `$` en los patrones.
"""

from __future__ import annotations

from urllib.parse import urlsplit

MAX_RULES = 10_000
MAX_PATTERN = 2_048


def _groups(text: str) -> dict[str, list[tuple[bool, str]]]:
    """Reglas por agente (en minúsculas). Varias líneas `user-agent` seguidas forman un grupo."""
    out: dict[str, list[tuple[bool, str]]] = {}
    agents: list[str] = []
    in_rules = False
    count = 0
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (p.strip() for p in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(value.lower())
            for a in agents:
                out.setdefault(a, [])
        elif key in ("allow", "disallow") and agents:
            in_rules = True
            if value and count < MAX_RULES:
                count += 1
                for a in agents:
                    out[a].append((key == "allow", value[:MAX_PATTERN]))
    return out


def _matches(pattern: str, path: str) -> bool:
    """`*` casa cualquier tramo; `$` al final ancla al final. Sin regex: lineal en la práctica."""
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


def allowed(text: str, agent: str, url: str) -> bool:
    """True si `agent` puede pedir `url` según el contenido de `robots.txt`."""
    parts = urlsplit(url)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    if path == "/robots.txt":
        return True
    groups = _groups(text)
    rules = groups.get(agent.lower())
    if rules is None:
        rules = groups.get("*")
    if not rules:
        return True
    best: tuple[int, bool] | None = None
    for allow, pattern in rules:
        if _matches(pattern, path):
            cand = (len(pattern), allow)
            if best is None or cand > best:  # más largo gana; empate, gana allow (True > False)
                best = cand
    return True if best is None else best[1]
