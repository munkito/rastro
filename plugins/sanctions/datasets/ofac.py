"""Analizador de las listas de OFAC (SDN.XML y CONSOLIDATED.XML, formato `sdnList`).

Sirve a los dos conjuntos (`ofac_sdn` y `ofac_cons`): tienen la misma estructura. Raíz `sdnList`,
una `sdnEntry` por entrada con `sdnType` (`Individual` o `Entity`; barcos y aeronaves se saltan),
`firstName` y `lastName` (en una entidad, el nombre va entero en `lastName`), `programList` y
`akaList`. Este formato no trae la fecha de inclusión, así que `listed_at` no se rellena.
"""

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import Element

from rastro_sdk.datasets import DatasetRecordIn

from ._names import children, iter_entries, join_names, make_record, text, unique_keys

KINDS = {"individual": "person", "entity": "organization"}


def _name(el: Element, kind: str) -> str:
    last = text(el, "lastName")
    return join_names(text(el, "firstName"), last) if kind == "person" else last


def _entry(entry: Element) -> DatasetRecordIn | None:
    kind = KINDS.get(text(entry, "sdnType").lower())
    if kind is None:
        return None
    akas = (_name(a, kind) for a in children(entry, "akaList", "aka"))
    return make_record(
        key=text(entry, "uid"),
        name=_name(entry, kind),
        kind=kind,
        aliases=[a for a in akas if a],
        programs=[text(p) for p in children(entry, "programList", "program")],
        ref=text(entry, "uid"),
    )


def parse(
    files: Mapping[str, Path], settings: Mapping[str, Any], partition: str | None
) -> Iterator[DatasetRecordIn]:
    """Un registro por persona o entidad; `data` = `program` y `ref` (el `uid` de OFAC)."""
    yield from unique_keys(_records(files))


def _records(files: Mapping[str, Path]) -> Iterator[DatasetRecordIn]:
    for url in sorted(files):
        for entry in iter_entries(Path(files[url]), "sdnList", ["sdnEntry"]):
            rec = _entry(entry)
            if rec is not None:
                yield rec
