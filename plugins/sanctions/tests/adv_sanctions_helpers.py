"""Ayudas de las pruebas adversariales de `sanctions`: analizadores declarados y XML propios.

Todos los nombres son inventados. Los analizadores se cargan con rastro_sdk.datasets_spec, como
hace el núcleo, y los transforms con FakeContext (sin red ni base de datos).
"""

import tempfile
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from rastro_sdk import InEntity, TransformSpec
from rastro_sdk.datasets import DatasetRecordIn
from rastro_sdk.datasets_spec import load_dataset_function
from rastro_sdk.loader import Package, load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG_DIR = Path(__file__).resolve().parents[1]
PKG: Package = load_manifest(PKG_DIR)
SPECS: dict[str, TransformSpec] = {s.id: s for s in load_transforms(PKG)}
PARSERS = {
    k: load_dataset_function(PKG, f"datasets/{k}.py:parse") for k in ("eu_fsf", "ofac", "un_sc")
}
LISTS = ("eu_fsf", "ofac_sdn", "ofac_cons", "un_sc")
PERSON = "sanctions.lists.person"
ORG = "sanctions.lists.organization"
INTERNAL = (KeyError, TypeError, IndexError, AttributeError, RecursionError, MemoryError)


def parse_xml(kind: str, xml: str | bytes) -> list[DatasetRecordIn]:
    """Pasa el XML por el analizador `kind` (`eu_fsf`, `ofac` o `un_sc`)."""
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "lista.xml"
        f.write_bytes(xml if isinstance(xml, bytes) else xml.encode("utf-8"))
        return list(PARSERS[kind]({"https://lista.example/f.xml": f}, {}, None))


def ofac_xml(entries: Iterable[str], extra: str = "") -> str:
    ns = "https://sanctionslistservice.ofac.treasury.gov/api/PublicationPreview/exports/XML"
    return (
        f'<?xml version="1.0" standalone="yes"?>{extra}<sdnList xmlns="{ns}">'
        "<publshInformation><Publish_Date>12/01/2026</Publish_Date></publshInformation>"
        + "".join(entries)
        + "</sdnList>"
    )


def ofac_entry(
    uid: object, last: str, first: str = "", typ: str = "Individual", akas: Iterable[str] = ()
) -> str:
    first_tag = f"<firstName>{escape(first)}</firstName>" if first else ""
    aka = "".join(
        f"<aka><uid>{uid}{i}</uid><type>a.k.a.</type><category>strong</category>"
        f"<lastName>{escape(a)}</lastName></aka>"
        for i, a in enumerate(akas)
    )
    return (
        f"<sdnEntry><uid>{uid}</uid>{first_tag}<lastName>{escape(last)}</lastName>"
        f"<sdnType>{typ}</sdnType><programList><program>TESTPROG</program></programList>"
        f"<akaList>{aka}</akaList></sdnEntry>"
    )


def un_xml(individuals: str = "", entities: str = "", extra: str = "") -> str:
    return (
        f'<?xml version="1.0"?>{extra}<CONSOLIDATED_LIST dateGenerated="2026-12-01">'
        f"<INDIVIDUALS>{individuals}</INDIVIDUALS><ENTITIES>{entities}</ENTITIES></CONSOLIDATED_LIST>"
    )


def un_individual(did: object, first: str, second: str = "", aliases: Iterable[str] = ()) -> str:
    al = "".join(
        f"<INDIVIDUAL_ALIAS><QUALITY>Good</QUALITY><ALIAS_NAME>{escape(a)}</ALIAS_NAME>"
        "</INDIVIDUAL_ALIAS>"
        for a in aliases
    )
    return (
        f"<INDIVIDUAL><DATAID>{did}</DATAID><FIRST_NAME>{escape(first)}</FIRST_NAME>"
        f"<SECOND_NAME>{escape(second)}</SECOND_NAME><UN_LIST_TYPE>TestList</UN_LIST_TYPE>"
        f"<LISTED_ON>2001-01-25</LISTED_ON>{al}</INDIVIDUAL>"
    )


def un_entity(did: object, name: str, aliases: Iterable[str] = ()) -> str:
    al = "".join(
        f"<ENTITY_ALIAS><ALIAS_NAME>{escape(a)}</ALIAS_NAME></ENTITY_ALIAS>" for a in aliases
    )
    return (
        f"<ENTITY><DATAID>{did}</DATAID><FIRST_NAME>{escape(name)}</FIRST_NAME>"
        f"<UN_LIST_TYPE>TestList</UN_LIST_TYPE><LISTED_ON>2002-01-01</LISTED_ON>{al}</ENTITY>"
    )


def eu_xml(entities: Iterable[str], extra: str = "") -> str:
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>{extra}'
        '<export xmlns="http://eu.europa.ec/fpi/fsd/export" '
        'generationDate="2026-12-01T10:00:00.000+01:00" globalFileId="1">'
        + "".join(entities)
        + "</export>"
    )


def eu_entity(lid: object, name: str, code: str = "person", aliases: Iterable[str] = ()) -> str:
    names = "".join(
        f'<nameAlias wholeName="{escape(n, {chr(34): "&quot;"})}" logicalId="{lid}{i}"/>'
        for i, n in enumerate([name, *aliases])
    )
    return (
        f'<sanctionEntity logicalId="{lid}" euReferenceNumber="EU.{lid}.1">'
        '<regulation programme="TST" publicationDate="2014-01-01" numberTitle="1/2014"/>'
        f'<subjectType code="{code}" classificationCode="X"/>{names}</sanctionEntity>'
    )


def rec(
    key: str,
    name: str,
    kind: str = "person",
    aliases: tuple[str, ...] = (),
    **data: Any,
) -> DatasetRecordIn:
    return DatasetRecordIn(
        key=key,
        name=name,
        kind=kind,
        aliases=aliases,
        data={"program": "TST", **data},  # type: ignore[arg-type]
    )


def make_ctx(
    lists: dict[str, list[DatasetRecordIn]] | None = None,
    *,
    only: Iterable[str] | None = None,
    generation_at: datetime | None = None,
) -> FakeContext:
    """FakeContext con las listas cargadas. `only`: nombres de las listas que sí existen."""
    ctx = FakeContext()
    present = set(LISTS if only is None else only)
    for name in LISTS:
        if name in present:
            ctx.datasets.load(
                f"sanctions.{name}",
                (lists or {}).get(name, []),
                generation_at=generation_at or datetime(2026, 12, 1, tzinfo=UTC),
            )
    return ctx


async def run(tid: str, value: str, ctx: FakeContext, **settings: Any) -> list[Any]:
    s = SPECS[tid]
    ctx.settings = {**s.settings_defaults(), **settings}
    return list(await s.func(InEntity(s.inputs[0], value, {}, "e1"), ctx))
