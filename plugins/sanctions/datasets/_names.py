"""Ayudas comunes de los analizadores de listas de sanciones (UE, OFAC, ONU).

Los ficheros pesan decenas de MB: se leen con `iterparse` y cada entrada se libera al acabar, así
que la memoria no crece con el fichero. Un fichero que no es la lista esperada (raíz distinta, XML
roto, sin ninguna entrada) es un error del conjunto: el núcleo deja la generación anterior en vez
de cargar registros inventados. Un documento con DTD o entidades se rechaza al analizarlo con
`defusedxml` (no por un prefijo, que se esquiva con un comentario largo o con UTF-16): ninguna de
las tres listas lo lleva y es la vía de las bombas de entidades.
"""

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import iterparse

from rastro_sdk.datasets import DatasetRecordIn, check_record

MAX_ALIASES = 50
MAX_NAME = 512
MAX_PROGRAM = 200
_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


class ListFormatError(ValueError):
    """El fichero no es la lista esperada (el núcleo conserva la generación anterior)."""


def local(tag: str) -> str:
    """Nombre de etiqueta sin espacio de nombres: `{urn:x}entry` → `entry`."""
    return tag.rpartition("}")[2]


def text(el: ET.Element | None, tag: str = "") -> str:
    """Texto de la etiqueta hija `tag` (o del propio elemento), con espacios simples."""
    if el is not None and tag:
        el = next((c for c in el if local(c.tag) == tag), None)
    return " ".join((el.text or "").split()) if el is not None else ""


def children(el: ET.Element, *path: str) -> list[ET.Element]:
    """Hijos que siguen `path` (`children(e, "akaList", "aka")`), por nombre local."""
    found = [el]
    for step in path:
        found = [c for parent in found for c in parent if local(c.tag) == step]
    return found


def iter_entries(path: Path, root: str, tags: Iterable[str]) -> Iterator[ET.Element]:
    """Elementos `tags` del XML, uno a uno y liberados después de usarlos.

    Error si la raíz no es `root`, si el XML está roto o si no hay ninguna entrada."""
    wanted = frozenset(tags)
    seen = False
    with path.open("rb") as fh:
        try:
            first = True
            for event, el in iterparse(
                fh, events=("start", "end"), forbid_dtd=True, forbid_entities=True
            ):
                if first:
                    first = False
                    if local(el.tag) != root:
                        raise ListFormatError(f"la raíz del XML no es «{root}»")
                if event == "end" and local(el.tag) in wanted:
                    seen = True
                    yield el
                    el.clear()
        except DefusedXmlException:
            raise ListFormatError("el XML lleva DTD o entidades, que no se admiten") from None
        except ET.ParseError:
            raise ListFormatError("XML no válido") from None
    if not seen:
        raise ListFormatError("el XML no tiene ninguna entrada")


def iso_date(raw: str) -> str | None:
    """`AAAA-MM-DD` (admite hora detrás) si es una fecha real; si no, None."""
    m = _DATE.match(raw.strip())
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except ValueError:
        return None


def join_names(*parts: str) -> str:
    return " ".join(p for p in parts if p)


def make_record(
    *,
    key: str,
    name: str,
    kind: str,
    aliases: Iterable[str] = (),
    programs: Iterable[str] = (),
    listed_at: str | None = None,
    ref: str = "",
) -> DatasetRecordIn | None:
    """Registro de una entrada, o None si no vale (sin clave o nombre, o inválido)."""
    name = name[:MAX_NAME]
    seen = {name.casefold()}
    alts: list[str] = []
    for alias in aliases:
        alias = alias[:MAX_NAME]
        if alias and alias.casefold() not in seen and len(alts) < MAX_ALIASES:
            seen.add(alias.casefold())
            alts.append(alias)
    progs = list(dict.fromkeys(p for p in programs if p))
    data = {
        "program": ", ".join(progs)[:MAX_PROGRAM],
        "listed_at": listed_at,
        "ref": ref[:64],
    }
    rec = DatasetRecordIn(
        key=key[:256],
        name=name,
        kind=kind,  # type: ignore[arg-type]
        aliases=tuple(alts),
        data={k: v for k, v in data.items() if v},
    )
    return rec if key and name and check_record(rec) is None else None


def unique_keys(records: Iterable[DatasetRecordIn]) -> Iterator[DatasetRecordIn]:
    """Pasa los registros; una clave repetida pasa a `clave#2`, `clave#3`… (nunca dos iguales)."""
    used: set[str] = set()
    count: dict[str, int] = {}
    for rec in records:
        key = rec.key
        if key in used:
            n = count.get(key, 1)
            while f"{key}#{n + 1}" in used:
                n += 1
            n += 1
            count[key] = n
            rec = replace(rec, key=f"{key}#{n}")
        used.add(rec.key)
        yield rec
