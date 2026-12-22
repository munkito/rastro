"""Integración de `vulns.kev` con el núcleo real (F6b-1 · fase 3): descarga con respx, PostgreSQL
y el transform `vulns.kev.cve` leyendo con `DbDatasets`."""
# ruff: noqa: F811, F401 - las fixtures vienen de `dataset_plugins` y se piden por nombre

import json
from pathlib import Path

import pytest
import respx

from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_sdk import InEntity
from tests.dataset_plugins import load, registry, row, run_transform, wiped

pytestmark = pytest.mark.usefixtures("wiped")
ID = "vulns.kev"
URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
FEED = {
    "vulnerabilities": [
        {
            "cveID": "CVE-2021-44228", "vendorProject": "Apache", "product": "Log4j2",
            "vulnerabilityName": "Log4Shell", "dateAdded": "2021-12-10", "dueDate": "2021-12-24",
            "knownRansomwareCampaignUse": "Known",
        },
        {"cveID": "cve-2023-0001", "knownRansomwareCampaignUse": "Unknown"},
        {"cveID": "no-es-cve"},
        "basura",
    ]
}  # fmt: skip


def cve(value: str) -> InEntity:
    return InEntity("rastro.CVE", value, {}, "e1")


def body(doc: object = FEED) -> bytes:
    return json.dumps(doc).encode()


async def test_cve_in_kev_is_flagged(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=body(), headers={"ETag": '"k1"'})
        out = await load(registry, tmp_path, ID)
    assert (out.status, out.records) == ("ok", 2)
    hit, _ = await run_transform(registry, "vulns", "vulns.kev.cve", cve(" cve-2021-44228 "))
    p = hit[0].properties
    assert p["kev"] is True and p["kev_ransomware"] is True and p["kev_vendor"] == "Apache"
    assert p["kev_added"] == "2021-12-10" and p["kev_due"] == "2021-12-24"
    sparse, _ = await run_transform(registry, "vulns", "vulns.kev.cve", cve("CVE-2023-0001"))
    assert sparse[0].properties["kev"] is True and "kev_vendor" not in sparse[0].properties
    miss, _ = await run_transform(registry, "vulns", "vulns.kev.cve", cve("CVE-2020-1111"))
    assert miss[0].properties["kev"] is False and miss[0].properties["kev_list_at"]


async def test_same_etag_is_unchanged(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        route = mock.get(URL)
        route.respond(200, content=body(), headers={"ETag": '"k1"'})
        first = await load(registry, tmp_path, ID)
        route.respond(304, headers={"ETag": '"k1"'})
        second = await load(registry, tmp_path, ID)
    assert (first.status, second.status) == ("ok", "unchanged")
    assert (await row(ID)).generation == 1


async def test_malformed_feed_keeps_current_generation(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=body(), headers={"ETag": '"k1"'})
        await load(registry, tmp_path, ID)
        for bad in (b"<html>oops</html>", body({"otra": []}), body({"vulnerabilities": {}})):
            mock.get(URL).respond(200, content=bad, headers={"ETag": '"k2"'})
            out = await load(registry, tmp_path, ID)
            current = await row(ID)
            assert out.status == "failed" and current.last_error
            assert (current.generation, current.records, current.etag) == (1, 2, '"k1"')
    hit, _ = await run_transform(registry, "vulns", "vulns.kev.cve", cve("CVE-2021-44228"))
    assert hit[0].properties["kev"] is True
