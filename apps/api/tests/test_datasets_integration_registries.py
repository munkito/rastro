"""Integración de `registries.sec_tickers` y `registries.borme` con el núcleo real (F6b-1 ·
fase 3): descarga con respx, PostgreSQL y los transforms leyendo con `DbDatasets`."""
# ruff: noqa: F811, F401 - las fixtures vienen de `dataset_plugins` y se piden por nombre

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import DatasetPartition
from rastro_sdk import InEntity
from tests.dataset_plugins import (
    Http,
    enable,
    load,
    registry,
    row,
    run_transform,
    set_settings,
    wiped,
)

pytestmark = pytest.mark.usefixtures("wiped")
SEC = "registries.sec_tickers"
SEC_URL = "https://www.sec.gov/files/company_tickers.json"
BORME = "registries.borme"
FIX = Path(__file__).resolve().parents[3] / "plugins/registries/tests/fixtures/borme"
SUMARIO = "https://www.boe.es/datosabiertos/api/borme/sumario/{}"
XML = "https://www.boe.es/diario_borme/xml.php?id=BORME-A-2024-1-{}"
NOT_FOUND = (
    b'<?xml version="1.0"?><response><status><code>404</code>'
    b"<text>no existe</text></status><data/></response>"
)
NOW = datetime(2024, 1, 3, 12, tzinfo=UTC)
TICKERS = {
    "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
    "1": {"cik_str": 1652044, "ticker": "GOOG", "title": "Alphabet Inc."},
    "2": {"cik_str": 1652044, "ticker": "GOOGL", "title": "Alphabet Inc."},
    "3": {"cik_str": "x", "ticker": "BAD", "title": "Mala"},
}


def org(name: str) -> InEntity:
    return InEntity("rastro.Organization", name, {}, "e1")


async def test_sec_name_to_cik_through_transform(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        mock.get(SEC_URL).respond(200, json=TICKERS, headers={"ETag": '"s1"'})
        out = await load(registry, tmp_path, SEC)
        agent = mock.calls.last.request.headers["User-Agent"]
    assert (out.status, out.records) == ("ok", 2) and "osint@ejemplo.es" in agent

    def submissions(url: str, **_: object) -> httpx.Response:
        assert url.endswith("CIK0001652044.json")
        return httpx.Response(200, json={"name": "Alphabet Inc.", "tickers": ["GOOG", "GOOGL"]},
                              request=httpx.Request("GET", url))  # fmt: skip

    res, _ = await run_transform(
        registry, "registries", "registries.sec.organization", org("Alphabet Inc"),
        http=Http(submissions),
    )  # fmt: skip
    p = res[0].properties
    assert p["cik"] == "0001652044" and p["sec_match"] == "Alphabet Inc." and p["tickers"] == [
        "GOOG", "GOOGL"]  # fmt: skip
    none, logs = await run_transform(
        registry, "registries", "registries.sec.organization", org("Zzzz Qqqq Corp")
    )
    assert none == [] and logs[0][0] == "info"


async def test_sec_unchanged_and_malformed(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        route = mock.get(SEC_URL)
        route.respond(200, json=TICKERS, headers={"ETag": '"s1"'})
        await load(registry, tmp_path, SEC)
        route.respond(304, headers={"ETag": '"s1"'})
        assert (await load(registry, tmp_path, SEC)).status == "unchanged"
        for bad in (b"{no json", json.dumps("texto").encode(), b"[1, 2]"):
            route.respond(200, content=bad, headers={"ETag": '"s2"'})
            assert (await load(registry, tmp_path, SEC)).status == "failed"
    current = await row(SEC)
    assert (current.generation, current.records, current.etag) == (1, 2, '"s1"')
    assert current.last_error


def sumario_site(published: dict[str, bytes], asked: list[str]) -> object:
    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.headers.get("Accept", ""))
        url = str(request.url)
        if "/sumario/" in url:
            return httpx.Response(200 if url[-8:] in published else 404,
                                  content=published.get(url[-8:], NOT_FOUND))  # fmt: skip
        return httpx.Response(200, content=(FIX / XMLS[url[-2:]]).read_bytes())

    return handler


XMLS = {"01": "alava_2024.xml", "28": "madrid_2018.xml", "41": "sevilla_2024.xml",
        "46": "valencia_2022.xml"}  # fmt: skip


async def test_borme_off_by_default_then_daily_load(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    first = await load(registry, tmp_path, BORME, now=NOW)
    assert first.status == "off" and (await row(BORME)).generation == 0
    await enable(BORME)
    await set_settings(BORME, {"backfill_days": 3})
    asked: list[str] = []
    sumario = (FIX / "sumario_20240102.xml").read_bytes()
    with respx.mock() as mock:
        mock.route(host="www.boe.es").mock(side_effect=sumario_site({"20240102": sumario}, asked))
        out = await load(registry, tmp_path, BORME, now=NOW)
    assert out.status == "ok" and out.records > 0
    assert asked and all("application/xml" in a for a in asked)  # el BOE da 400 con */*
    parts = {p.partition: p.status for p in await partitions()}
    assert parts == {"2024-01-03": "empty", "2024-01-02": "ok", "2024-01-01": "empty"}
    hits, _ = await run_transform(
        registry, "registries", "registries.borme.company",
        InEntity("rastro.Company", "OPCION FOTOVOLTAICA 19, SOCIEDAD LIMITADA", {}, "e1"),
        settings={"min_score": 90},
    )  # fmt: skip
    assert hits[0].properties["borme_acts"]
    assert any(e.link_label.startswith("nombramiento") for e in hits[1:])
    miss, logs = await run_transform(
        registry, "registries", "registries.borme.company", InEntity("rastro.Company", "Nada SA",
        {}, "e2"), settings={"min_score": 90},
    )  # fmt: skip
    assert miss == [] and logs[-1][0] == "info"


async def partitions() -> list[DatasetPartition]:
    async with AsyncSession(get_engine()) as db:
        return list((await db.scalars(select(DatasetPartition))).all())


async def test_borme_unpublished_days_are_empty_not_failed(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    await load(registry, tmp_path, BORME)  # crea la fila
    await enable(BORME)
    await set_settings(BORME, {"backfill_days": 2})
    with respx.mock() as mock:
        mock.route(host="www.boe.es").mock(side_effect=sumario_site({}, []))
        out = await load(registry, tmp_path, BORME, now=NOW)
    assert out.status == "ok"
    assert {p.status for p in await partitions()} == {"empty"}
    assert (await row(BORME)).last_error is None
