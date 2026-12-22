"""Analizador de la lista consolidada del Consejo de Seguridad de la ONU (`consolidated.xml`).

Raíz `CONSOLIDATED_LIST` con `INDIVIDUALS/INDIVIDUAL` y `ENTITIES/ENTITY`. En un individuo el nombre
son `FIRST_NAME` a `FOURTH_NAME` en ese orden; en una entidad, `FIRST_NAME` es el nombre entero. Los
alias salen de `INDIVIDUAL_ALIAS` y `ENTITY_ALIAS` (`ALIAS_NAME`, a veces vacío). El programa es
`UN_LIST_TYPE` (el régimen de sanciones) y la referencia, `REFERENCE_NUMBER` (QDi.001…).
"""

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import Element

from rastro_sdk.datasets import DatasetRecordIn

from ._names import (
    children,
    iso_date,
    iter_entries,
    join_names,
    local,
    make_record,
    text,
    unique_keys,
)

PARTS = ("FIRST_NAME", "SECOND_NAME", "THIRD_NAME", "FOURTH_NAME")


def _entry(entry: Element) -> DatasetRecordIn | None:
    person = local(entry.tag) == "INDIVIDUAL"
    name = join_names(*(text(entry, p) for p in PARTS)) if person else text(entry, "FIRST_NAME")
    alias_tag = "INDIVIDUAL_ALIAS" if person else "ENTITY_ALIAS"
    return make_record(
        key=text(entry, "DATAID"),
        name=name,
        kind="person" if person else "organization",
        aliases=[text(a, "ALIAS_NAME") for a in children(entry, alias_tag)],
        programs=[text(entry, "UN_LIST_TYPE")],
        listed_at=iso_date(text(entry, "LISTED_ON")),
        ref=text(entry, "REFERENCE_NUMBER"),
    )


def parse(
    files: Mapping[str, Path], settings: Mapping[str, Any], partition: str | None
) -> Iterator[DatasetRecordIn]:
    """Un registro por individuo o entidad; `data` = `program`, `listed_at` y `ref`."""
    yield from unique_keys(_records(files))


def _records(files: Mapping[str, Path]) -> Iterator[DatasetRecordIn]:
    for url in sorted(files):
        path = Path(files[url])
        for entry in iter_entries(path, "CONSOLIDATED_LIST", ["INDIVIDUAL", "ENTITY"]):
            rec = _entry(entry)
            if rec is not None:
                yield rec
