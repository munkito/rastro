"""Analizador del conjunto `registries.borme` (modo `daily`):
un registro por anuncio de la sección A.

`files` son los XML de provincia de un día (los que devolvió `urls_for_day`). Se leen en streaming
con `defusedxml` (sin DTD, entidades ni recursos externos). Un fichero con otra estructura o mal
formado es un error (el núcleo deja la generación anterior); un anuncio suelto que no se entiende
se salta. Registro: `key` `<boletín>/<número>`, `name` la sociedad (kind `organization`) y `data`
con los actos (ver `borme_parse`), la fecha, la provincia y el enlace al anuncio. Solo se indexa la
sociedad: las personas viajan dentro de `data` y no se buscan por nombre.
"""

import json
import re
from collections.abc import Iterator, Mapping
from datetime import date
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import ParseError

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import iterparse

from rastro_sdk.datasets import DatasetRecordIn, check_record

from .borme_parse import parse_announcement, squash_dots

MAX_DATA_BYTES = 16 * 1024
SHORT_TEXT = 200
BULLETIN_RE = re.compile(r"^BORME-A-\d{4}-\d{1,4}-\d{2}$")
TXT_URL = "https://www.boe.es/diario_borme/txt.php?id={}"
PDF_PREFIX = "https://www.boe.es/borme/dias/"
_META_TAGS = {"identificador", "titulo", "fecha_publicacion", "url_pdf"}


class BormeFormatError(ValueError):
    """El fichero no es un XML de la sección A del BORME (o está mal formado)."""


def _size(data: Mapping[str, Any]) -> int:
    return len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _shrink_once(data: dict[str, Any]) -> bool:
    acts: list[dict[str, Any]] = data["acts"]
    for i in range(len(acts) - 1, -1, -1):  # primero se sacrifican los actos de solo texto
        if "appointments" not in acts[i] and acts[i]["type"] != "constitution":
            del acts[i]
            return True
    for i in range(len(acts) - 1, -1, -1):
        people: list[Any] | None = acts[i].get("appointments")
        if people:
            del people[len(people) // 2 :]
            if not people:
                del acts[i]
            return True
    if acts:
        acts.pop()
        return True
    return False


def fit(data: dict[str, Any]) -> dict[str, Any] | None:
    """Recorta los actos hasta que `data` cabe en 16 KiB; marca `truncated`. None si no cabe."""
    if _size(data) <= MAX_DATA_BYTES:
        return data
    data["truncated"] = True
    for act in data["acts"]:
        if "text" in act:
            act["text"] = act["text"][:SHORT_TEXT]
    while _size(data) > MAX_DATA_BYTES:
        if not _shrink_once(data):
            return None
    return data


def _iso_day(raw: str) -> str | None:
    try:
        return (
            date(int(raw[:4]), int(raw[4:6]), int(raw[6:8])).isoformat() if len(raw) == 8 else None
        )
    except ValueError:
        return None


def _announcements(path: Path) -> Iterator[tuple[dict[str, str], str, str]]:
    """(metadatos, título, párrafo) de cada anuncio del XML. Lanza `BormeFormatError`."""
    meta: dict[str, str] = {}
    in_meta = seen_text = False
    texto: Any = None
    title: str | None = None
    depth = 0
    try:
        with path.open("rb") as fh:
            for event, elem in iterparse(fh, events=("start", "end"), forbid_dtd=True):
                tag = elem.tag
                if event == "start":
                    if depth == 0 and tag != "documento":
                        raise BormeFormatError(f"{path.name}: la raíz es {tag!r}, no 'documento'")
                    depth += 1
                    in_meta = in_meta or tag == "metadatos"
                    if tag == "texto":
                        seen_text, texto = True, elem
                    continue
                depth -= 1
                if tag == "metadatos":
                    in_meta = False
                elif in_meta and tag in _META_TAGS and tag not in meta:
                    meta[tag] = (elem.text or "").strip()
                elif tag == "p" and seen_text:
                    kind = elem.get("class", "")
                    text = "".join(elem.itertext())
                    if kind == "articulo":
                        title = text
                    elif kind == "parrafo" and title is not None:
                        yield meta, title, text
                        title = None
                    if texto is not None:
                        texto.clear()  # memoria constante: ya se ha leído el párrafo
    except (ParseError, DefusedXmlException) as exc:
        raise BormeFormatError(f"{path.name}: XML no válido ({type(exc).__name__})") from None
    if not meta or not seen_text:
        raise BormeFormatError(f"{path.name}: no trae metadatos y texto del BORME")


def _records(path: Path, seen: set[str]) -> Iterator[DatasetRecordIn]:
    for meta, title, body in _announcements(path):
        bulletin = meta.get("identificador", "")
        day = _iso_day(meta.get("fecha_publicacion", ""))
        if not BULLETIN_RE.fullmatch(bulletin) or day is None:
            raise BormeFormatError(f"{path.name}: metadatos sin identificador o fecha válidos")
        ann = parse_announcement(title, body)
        if ann is None:
            continue
        data: dict[str, Any] = {
            "bulletin": bulletin,
            "date": day,
            "province": meta.get("titulo", "")[:100],
            "url": TXT_URL.format(bulletin),
            **ann.to_dict(),
        }
        pdf = meta.get("url_pdf", "")
        if pdf.startswith(PDF_PREFIX) and len(pdf) <= 300:
            data["pdf"] = pdf
        fitted = fit(data)
        if fitted is None:
            continue
        key = f"{bulletin}/{ann.number}"
        n = 1
        while key in seen:
            n += 1
            key = f"{bulletin}/{ann.number}#{n}"
        alias = squash_dots(ann.company)
        aliases = (alias,) if alias != ann.company else ()
        rec = DatasetRecordIn(
            key=key, name=ann.company, kind="organization", aliases=aliases, data=fitted
        )
        if check_record(rec) is None:
            seen.add(key)
            yield rec


def parse(
    files: Mapping[str, Path], settings: Mapping[str, Any], partition: str | None
) -> Iterator[DatasetRecordIn]:
    """Registros de los XML de provincia de un día (`files`: URL → ruta del fichero)."""
    seen: set[str] = set()
    for url in sorted(files):
        yield from _records(Path(files[url]), seen)
