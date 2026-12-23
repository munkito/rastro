"""Analizador de las huellas abiertas de `enthec/webappanalyzer` (GPL-3.0; F6b-2 D5).

Recibe `src/technologies/{_,a..z}.json` y `src/categories.json`. Cada tecnología se reduce a lo
que el transform puede comprobar sin ejecutar JavaScript (cabeceras, cookies, `meta`, HTML,
`script src` y URL), más `implies`, `requires`, categorías y web. Lo demás (`js`, `dom`, `dns`,
`xhr`, descripción, iconos, precios) se descarta.

Las expresiones son de un tercero: cada una se comprueba con RE2 (motor lineal, sin retroceso) y
se descarta la que no compila (referencias hacia atrás, anticipaciones) o pasa de los topes. El
transform vuelve a comprobarlas al cargarlas.

El lector de conjuntos solo da `get(clave)`, sin recorrer todos los registros, así que las huellas
se empaquetan en trozos de menos de 16 KiB (`fp:0000`, `fp:0001`…) y un registro `index` dice
cuántos hay; `categories` guarda los nombres de las categorías.
"""

import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import re2

from rastro_sdk.datasets import MAX_DATA_BYTES, DatasetRecordIn

MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_TECHS = 20_000
MAX_NAME = 128
MAX_PATTERN = 1_000  # caracteres de una expresión (sin sus etiquetas)
MAX_TAGS = 200  # caracteres de las etiquetas `\;version:…\;confidence:…`
MAX_PATTERNS = 50  # por campo de una tecnología
MAX_KEY = 100  # nombre de cabecera, cookie o meta
MAX_LINKS = 20  # implies y requires
MAX_CATS = 10
CHUNK_BYTES = MAX_DATA_BYTES - 1024
SEP = "\\;"

_OPTIONS = re2.Options()
_OPTIONS.log_errors = False
_OPTIONS.case_sensitive = False
_OPTIONS.max_mem = 1 << 20  # programa compilado de 1 MiB como mucho


class _Stats:
    def __init__(self) -> None:
        self.dropped = 0


def _valid_regex(pattern: str) -> bool:
    try:
        re2.compile(pattern, _OPTIONS)
    except Exception:  # re2.error, y lo que lance el binding con entradas raras
        return False
    return True


def _pattern(raw: object, stats: _Stats) -> str | None:
    """La expresión con sus etiquetas, o None si no vale."""
    if not isinstance(raw, str):
        stats.dropped += 1
        return None
    regex, _, tags = raw.partition(SEP)
    if len(regex) > MAX_PATTERN or len(tags) > MAX_TAGS or "\x00" in raw:
        stats.dropped += 1
        return None
    if regex and not _valid_regex(regex):
        stats.dropped += 1
        return None
    return raw


def _patterns(raw: object, stats: _Stats) -> list[str]:
    items = raw if isinstance(raw, list) else [raw]
    out = [p for item in items[:MAX_PATTERNS] if (p := _pattern(item, stats)) is not None]
    return out


def _keyed(raw: object, stats: _Stats, *, many: bool) -> dict[str, Any]:
    """`{nombre: patrón}` (cabeceras, cookies) o `{nombre: [patrones]}` (meta)."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for key, value in list(raw.items())[:MAX_PATTERNS]:
        if not isinstance(key, str) or not key or len(key) > MAX_KEY:
            continue
        pats = _patterns(value, stats)
        if pats:
            out[key.lower()] = pats if many else pats[0]
    return out


def _names(raw: object) -> list[str]:
    items = raw if isinstance(raw, list) else [raw]
    return [
        s for s in items[:MAX_LINKS] if isinstance(s, str) and 0 < len(s) <= MAX_NAME + MAX_TAGS
    ]


def _website(raw: object) -> str | None:
    if isinstance(raw, str) and raw.startswith(("https://", "http://")) and len(raw) <= 300:
        return raw
    return None


def compact(name: str, raw: Mapping[str, Any], stats: _Stats) -> dict[str, Any]:
    """Huella reducida de una tecnología (sin `js`, `dom`, `dns` ni textos)."""
    fp: dict[str, Any] = {"n": name}
    cats = raw.get("cats")
    if isinstance(cats, list):
        ints = [c for c in cats[:1000] if isinstance(c, int) and not isinstance(c, bool)]
        fp["c"] = ints[:MAX_CATS]
    for short, field in (("h", "headers"), ("k", "cookies")):
        if found := _keyed(raw.get(field), stats, many=False):
            fp[short] = found
    if found := _keyed(raw.get("meta"), stats, many=True):
        fp["m"] = found
    for short, field in (("t", "html"), ("s", "scriptSrc"), ("u", "url")):
        if field in raw and (pats := _patterns(raw[field], stats)):
            fp[short] = pats
    for short, field in (("i", "implies"), ("r", "requires")):
        if field in raw and (names := _names(raw[field])):
            fp[short] = names
    if site := _website(raw.get("website")):
        fp["w"] = site
    return fp  # sin patrones también vale: se detecta por el `implies` de otra


def _size(data: object) -> int:
    return len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _shrink(fp: dict[str, Any]) -> dict[str, Any] | None:
    """Quita patrones de HTML (los más largos) hasta que la huella quepa en un trozo."""
    while _size(fp) > CHUNK_BYTES:
        if not fp.get("t"):
            return None
        fp["t"] = fp["t"][:-1]
    return fp


def _load(path: Path) -> Any:
    with Path(path).open("rb") as fh:
        body = fh.read(MAX_FILE_BYTES + 1)
    if len(body) > MAX_FILE_BYTES:
        raise ValueError(f"{Path(path).name}: pasa de {MAX_FILE_BYTES} bytes")
    return json.loads(body.decode("utf-8", "replace"))


def _categories(data: object) -> dict[str, str]:
    if not isinstance(data, dict):
        return {}
    out: dict[str, str] = {}
    for key, value in list(data.items())[:1000]:
        name = value.get("name") if isinstance(value, dict) else None
        if isinstance(key, str) and key.isdigit() and isinstance(name, str) and 0 < len(name) <= 80:
            out[key] = name
    return out


def _technologies(files: Mapping[str, Path], stats: _Stats) -> Iterator[dict[str, Any]]:
    seen: set[str] = set()
    for url in sorted(files):
        if "/technologies/" not in url:
            continue
        data = _load(files[url])
        if not isinstance(data, dict):
            raise ValueError(f"{url.rsplit('/', 1)[-1]}: no es un objeto JSON")
        for name, raw in data.items():
            if len(seen) >= MAX_TECHS:
                return
            if not isinstance(name, str) or not name.strip() or len(name) > MAX_NAME:
                continue
            if name in seen or not isinstance(raw, dict):
                continue
            fp = _shrink(compact(name, raw, stats))
            if fp is not None:
                seen.add(name)
                yield fp


def _chunks(fps: Iterator[dict[str, Any]]) -> Iterator[list[dict[str, Any]]]:
    chunk: list[dict[str, Any]] = []
    size = 16  # `{"t":[]}` y margen
    for fp in fps:
        cost = _size(fp) + 1
        if chunk and size + cost > CHUNK_BYTES:
            yield chunk
            chunk, size = [], 16
        chunk.append(fp)
        size += cost
    if chunk:
        yield chunk


def parse(
    files: Mapping[str, Path], settings: Mapping[str, Any], partition: str | None
) -> Iterator[DatasetRecordIn]:
    """Trozos `fp:NNNN` con las huellas, `categories` e `index` (al final, con los totales)."""
    stats = _Stats()
    cats: dict[str, str] = {}
    for url in files:
        if url.endswith("/categories.json"):
            cats = _categories(_load(files[url]))
    total = count = 0
    for count, chunk in enumerate(_chunks(_technologies(files, stats)), start=1):
        total += len(chunk)
        yield DatasetRecordIn(key=f"fp:{count - 1:04d}", name=f"huellas {count}", data={"t": chunk})
    if not total:
        raise ValueError("las huellas no traen ninguna tecnología que se pueda comprobar")
    if _size(cats) <= CHUNK_BYTES:
        yield DatasetRecordIn(key="categories", name="categorías", data={"c": cats})
    yield DatasetRecordIn(
        key="index",
        name="índice de huellas",
        data={"chunks": count, "technologies": total, "dropped_patterns": stats.dropped},
    )
