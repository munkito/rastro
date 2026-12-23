"""Comparación de la página con las huellas, como Wappalyzer sin JavaScript (F6b-2 D5).

Campos: cabeceras, cookies, `meta`, HTML, `script src` y URL. Por tecnología, la confianza es la
suma de la de cada coincidencia (100 si la etiqueta no dice otra), hasta 100; la versión, la más
larga encontrada. Después:

- `requires`: una tecnología que pide otra solo cuenta si la otra también está;
- `implies`: añade las implicadas (con la confianza menor de las dos), como mucho a 3 saltos.

El motor es lineal (RE2) y la entrada tiene tope (`_fetch`); aun así hay un plazo total: al
agotarlo se para y se devuelve lo encontrado, con aviso (`timed_out`).
"""

import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from ._fetch import Page
from ._patterns import SEP, Hit, match

DEADLINE_SECONDS = 10.0
MAX_IMPLY_DEPTH = 3
MAX_DETECTIONS = 200


@dataclass
class Detection:
    name: str
    confidence: int = 0
    version: str = ""
    categories: list[int] = field(default_factory=list)
    website: str = ""

    def add(self, hit: Hit) -> None:
        self.confidence = min(100, self.confidence + hit.confidence)
        if len(hit.version) > len(self.version):
            self.version = hit.version


@dataclass
class Result:
    found: dict[str, Detection]
    timed_out: bool = False


def _as_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _cookie_value(cookies: Mapping[str, str], name: str) -> str | None:
    if name.endswith("*"):
        prefix = name[:-1]
        return next((v for k, v in cookies.items() if prefix and k.startswith(prefix)), None)
    return cookies.get(name)


def _keyed_hits(spec: Any, values: Callable[[str], Iterable[str]]) -> Iterable[Hit]:
    if not isinstance(spec, dict):
        return
    for key, pats in spec.items():
        if not isinstance(key, str):
            continue
        texts = list(values(key))
        for raw in _as_list(pats):
            for text in texts:
                if hit := match(raw, text):
                    yield hit
                    break


def _hits(fp: Mapping[str, Any], page: Page) -> Iterable[Hit]:
    yield from _keyed_hits(fp.get("h"), lambda k: _opt(page.headers.get(k)))
    yield from _keyed_hits(fp.get("k"), lambda k: _opt(_cookie_value(page.cookies, k)))
    yield from _keyed_hits(fp.get("m"), lambda k: page.meta.get(k, []))
    for raw in _as_list(fp.get("t")):
        if page.html and (hit := match(raw, page.html)):
            yield hit
    for raw in _as_list(fp.get("s")):
        for src in page.scripts:
            if hit := match(raw, src):
                yield hit
                break
    for raw in _as_list(fp.get("u")):
        if hit := match(raw, page.url):
            yield hit


def _opt(value: str | None) -> list[str]:
    return [] if value is None else [value]


def _detection(fp: Mapping[str, Any]) -> Detection:
    cats = fp.get("c")
    site = fp.get("w")
    return Detection(
        name=str(fp["n"]),
        categories=[c for c in cats if isinstance(c, int)] if isinstance(cats, list) else [],
        website=site if isinstance(site, str) else "",
    )


def _split(raw: str) -> tuple[str, int]:
    name, *tags = raw.split(SEP)
    confidence = 100
    for tag in tags:
        key, _, value = tag.partition(":")
        if key == "confidence" and value.isdigit():
            confidence = min(int(value), 100)
    return name.strip(), confidence


def _imply(found: dict[str, Detection], by_name: Mapping[str, Mapping[str, Any]]) -> None:
    frontier = list(found)
    for _ in range(MAX_IMPLY_DEPTH):
        nxt: list[str] = []
        for name in frontier:
            parent = found[name]
            for raw in _as_list(by_name.get(name, {}).get("i")):
                implied, conf = _split(raw)
                fp = by_name.get(implied)
                if fp is None or implied in found or len(found) >= MAX_DETECTIONS:
                    continue
                det = _detection(fp)
                det.confidence = min(parent.confidence, conf)
                found[implied] = det
                nxt.append(implied)
        frontier = nxt


def _required_ok(fp: Mapping[str, Any], found: Mapping[str, Detection]) -> bool:
    return all(_split(r)[0] in found for r in _as_list(fp.get("r")))


def detect(
    fingerprints: Iterable[Mapping[str, Any]],
    page: Page,
    *,
    deadline: float | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Result:
    """Tecnologías detectadas en la página. Para al agotar el plazo (`timed_out`)."""
    end = clock() + (DEADLINE_SECONDS if deadline is None else deadline)
    found: dict[str, Detection] = {}
    by_name: dict[str, Mapping[str, Any]] = {}
    timed_out = False
    for fp in fingerprints:
        name = fp.get("n")
        if not isinstance(name, str):
            continue
        by_name.setdefault(name, fp)
        if timed_out:
            continue  # se siguen indexando los nombres para `implies`, sin comparar
        if clock() > end:
            timed_out = True
            continue
        for hit in _hits(fp, page):
            det = found.get(name)
            if det is None:
                if len(found) >= MAX_DETECTIONS:
                    break
                det = found[name] = _detection(fp)
            det.add(hit)
    for name in [n for n, _ in found.items() if not _required_ok(by_name[n], found)]:
        found.pop(name, None)
    _imply(found, by_name)
    for name in [n for n in found if not _required_ok(by_name[n], found)]:
        found.pop(name, None)
    return Result(found, timed_out)
