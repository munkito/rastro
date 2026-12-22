"""Analizador de la lista consolidada de sanciones financieras de la UE (XML FSF, ~33 MB).

Raíz `export`, una `sanctionEntity` por entrada con `subjectType` (`person` o `enterprise`), varias
`nameAlias` (la primera es el nombre principal; `wholeName` o, si falta, nombre + apellidos) y una
o más `regulation` con el programa y la entrada en vigor. Barcos y aeronaves se saltan. La fecha de
inclusión es `designationDate` si existe y, si no, la entrada en vigor o publicación más antigua.
"""

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import Element

from rastro_sdk.datasets import DatasetRecordIn

from ._names import children, iso_date, iter_entries, join_names, make_record, unique_keys

KINDS = {"person": "person", "p": "person", "enterprise": "organization", "e": "organization"}


def _alias_name(alias: Element) -> str:
    whole = " ".join((alias.get("wholeName") or "").split())
    if whole:
        return whole
    return join_names(*(" ".join((alias.get(a) or "").split()) for a in
                        ("firstName", "middleName", "lastName")))  # fmt: skip


def _kind(entry: Element) -> str | None:
    for subject in children(entry, "subjectType"):
        for attr in ("code", "classificationCode"):
            kind = KINDS.get((subject.get(attr) or "").strip().lower())
            if kind:
                return kind
    return None


def _entry(entry: Element) -> DatasetRecordIn | None:
    kind = _kind(entry)
    if kind is None:
        return None
    names = [n for n in map(_alias_name, children(entry, "nameAlias")) if n]
    if not names:
        return None
    regs = children(entry, "regulation")
    dates = [
        d
        for r in regs
        if (
            d := iso_date(r.get("entryIntoForceDate") or "")
            or iso_date(r.get("publicationDate") or "")
        )
    ]
    listed = iso_date(entry.get("designationDate") or "") or (min(dates) if dates else None)
    key = (entry.get("logicalId") or entry.get("euReferenceNumber") or "").strip()
    return make_record(
        key=key,
        name=names[0],
        kind=kind,
        aliases=names[1:],
        programs=[(r.get("programme") or "").strip() for r in regs],
        listed_at=listed,
        ref=(entry.get("euReferenceNumber") or "").strip(),
    )


def parse(
    files: Mapping[str, Path], settings: Mapping[str, Any], partition: str | None
) -> Iterator[DatasetRecordIn]:
    """Un registro por persona o empresa; `data` = `program`, `listed_at`, `ref` (los que haya)."""
    yield from unique_keys(_records(files))


def _records(files: Mapping[str, Path]) -> Iterator[DatasetRecordIn]:
    for url in sorted(files):
        for entry in iter_entries(Path(files[url]), "export", ["sanctionEntity"]):
            rec = _entry(entry)
            if rec is not None:
                yield rec
