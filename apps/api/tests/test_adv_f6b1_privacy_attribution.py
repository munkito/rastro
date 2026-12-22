"""F6b1-12 y F6b1-27: la atribución de la fuente viaja en la procedencia de cada aportación
(entidades y enlaces) y los informes PDF y DOCX acaban con «Fuentes y atribuciones»."""

# ruff: noqa: E501

import io
from typing import Any

import httpx
import pytest
from docx import Document
from pypdf import PdfReader

from rastro_api.main import app
from rastro_worker.reports import run_report
from tests.conftest import Client
from tests.f6b1_privacy_support import CONTACT, run_once, set_contact
from tests.test_adv_f6b1_privacy_minimise import XON_BODY

NOMINATIM = "geo.nominatim.address_to_location"
GEO = [{"lat": "40.4168", "lon": "-3.7038", "display_name": "Calle Mayor, Madrid"}]


def dispatch(request: httpx.Request) -> httpx.Response:
    """Una respuesta verosímil por servidor, para las fuentes que exigen atribución."""
    host = request.url.host
    if "nominatim" in host and "/reverse" in request.url.path:
        return httpx.Response(
            200, json={"display_name": "Calle Mayor 1, Madrid", "address": {"road": "Calle Mayor"}}
        )
    if "nominatim" in host:
        return httpx.Response(200, json=GEO)
    if "xposedornot" in host:
        return httpx.Response(200, json=XON_BODY)
    if "first.org" in host:
        body = {"status": "OK", "data": [{"cve": "CVE-2021-44228", "epss": "0.97",
                                          "percentile": "0.999", "date": "2026-12-21"}]}  # fmt: skip
        return httpx.Response(200, json=body)
    if "osv" in host:
        vuln = {
            "id": "GHSA-jfh8-c2jp-5v3q",
            "aliases": ["CVE-2021-44228"],
            "license": "CC-BY-4.0",
            "database_specific": {"license": "CC-BY-4.0", "github_reviewed": True},
            "affected": [
                {
                    "package": {"ecosystem": "Maven", "name": "org.apache.logging.log4j:log4j-core"},
                    "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "2.0"}, {"fixed": "2.15.0"}]}],
                }
            ],
        }  # fmt: skip
        return httpx.Response(200, json={**vuln, "vulns": [vuln]})
    if "circl" in host:
        body = {"FileName": "kernel32.dll", "FileSize": "100", "SHA-1": "3A" * 20,
                "ProductCode": {"ProductName": "Windows"}, "hashlookup:trust": 90}  # fmt: skip
        return httpx.Response(200, json=body)
    return httpx.Response(200, json={})


@pytest.fixture(autouse=True)
def _contact(monkeypatch: pytest.MonkeyPatch) -> None:
    set_contact(monkeypatch, CONTACT)


def provenance_of(st: dict[str, Any], tid: str) -> list[dict[str, Any]]:
    out = []
    for obj in [*st["entities"], *st["links"]]:
        out += [p for p in obj["provenance"] if p["transform_id"] == tid]
    return out


SOURCES = [
    ("registries.borme.company", "Boletín Oficial del Estado"),
    ("geo.nominatim.address_to_location", "OpenStreetMap"),
    ("geo.nominatim.location_to_address", "ODbL"),
    ("vulns.hashlookup.hash", "CIRCL"),
    ("breaches.xposedornot.email", "XposedOrNot"),
    ("vulns.epss.cve", "FIRST"),
    ("vulns.osv.cve", "OSV"),
]


async def test_catalog_shows_license_and_attribution(admin: Client) -> None:
    """F6b1-12 / F6b1-27: `source_info` de cada fuente obligada lleva licencia y atribución."""
    listed = {t["id"]: t for t in (await admin.get("/api/transforms")).json()}
    for tid, word in SOURCES:
        info = listed[tid]["source_info"]
        assert info and info["license"], tid
        assert info["attribution"] and word.lower() in info["attribution"].lower(), (tid, info)


@pytest.mark.parametrize(("tid", "word"), SOURCES[1:])
async def test_every_contribution_carries_attribution(admin: Client, tid: str, word: str) -> None:
    """F6b1-12: cada entidad y cada enlace creados guardan la atribución en su procedencia."""
    _, job, st, seen = await run_once(admin, tid, dispatch)
    assert job["status"] == "done", job
    assert seen.count >= 1
    prov = provenance_of(st, tid)
    if not prov:
        pytest.skip(f"respuesta simulada sin resultados para {tid}")
    for p in prov:
        assert p["attribution"] and word.lower() in p["attribution"].lower(), p
    for link in st["links"]:
        mine = [p for p in link["provenance"] if p["transform_id"] == tid]
        assert all(p["attribution"] for p in mine)


async def test_osv_adds_record_license_to_attribution(admin: Client) -> None:
    """F6b1-12: OSV añade la licencia de cada registro («Licencia del registro: …»)."""
    _, job, st, _ = await run_once(admin, "vulns.osv.cve", dispatch)
    assert job["status"] == "done", job
    prov = provenance_of(st, "vulns.osv.cve")
    if not prov:
        pytest.skip("respuesta simulada de OSV sin resultados")
    assert all("CC-BY-4.0" in p["attribution"] for p in prov), [p["attribution"] for p in prov]


async def test_source_without_attribution_gets_none(admin: Client) -> None:
    """Una fuente sin atribución no recibe una inventada (ni la de otra fuente)."""
    _, job, st, _ = await run_once(admin, "registries.gleif.organization", dispatch)
    assert job["status"] in ("done", "error")
    for p in provenance_of(st, "registries.gleif.organization"):
        assert not p["attribution"], p


def report_ctx() -> dict[str, Any]:
    return {"redis": app.state.redis, "catalog": app.state.catalog, "reports": app.state.reports}


async def make_report(admin: Client, gid: str, fmt: str, lang: str = "es") -> bytes:
    r = await admin.post(
        f"/api/graphs/{gid}/reports", json={"format": fmt, "scope": "graph", "lang": lang}
    )
    assert r.status_code == 202, r.text
    assert await run_report(report_ctx(), r.json()["id"]) == "done"
    f = await admin.get(f"/api/reports/{r.json()['id']}/file")
    assert f.status_code == 200, f.text
    return f.content


def pdf_text(data: bytes) -> str:
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)


def docx_text(data: bytes) -> str:
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    parts += [c.text for t in doc.tables for row in t.rows for c in row.cells]
    return "\n".join(parts)


@pytest.mark.parametrize(("fmt", "extract"), [("core.pdf", pdf_text), ("core.docx", docx_text)])
async def test_report_ends_with_sources_and_attributions(
    admin: Client, fmt: str, extract: Any
) -> None:
    """F6b1-12: el informe lleva «Fuentes y atribuciones» con la atribución de OSM/ODbL."""
    gid, job, _, _ = await run_once(admin, NOMINATIM, dispatch)
    assert job["status"] == "done", job
    text = extract(await make_report(admin, gid, fmt))
    assert "Fuentes y atribuciones" in text
    tail = text.rsplit("Fuentes y atribuciones", 1)[1]
    assert "OpenStreetMap" in tail and "ODbL" in tail


async def test_report_lists_each_source_once(admin: Client) -> None:
    """F6b1-12: una fila por fuente distinta, no una por entidad ni por enlace."""
    gid, job, st, _ = await run_once(admin, NOMINATIM, dispatch)
    assert job["status"] == "done", job
    assert len(provenance_of(st, NOMINATIM)) >= 2  # entidad y enlace
    text = docx_text(await make_report(admin, gid, "core.docx"))
    tail = text.rsplit("Fuentes y atribuciones", 1)[1]
    assert tail.count("licencia ODbL") == 1, tail


async def test_report_without_sourced_data_has_no_invented_attribution(admin: Client) -> None:
    """Un grafo solo con entidades manuales no cita fuentes que no usó."""
    from tests.graph_api_helpers import add, new_graph, post_ok

    _, gid = await new_graph(admin)
    await post_ok(admin, gid, 0, add("ejemplo.com"))
    text = docx_text(await make_report(admin, gid, "core.docx"))
    tail = text.rsplit("Fuentes y atribuciones", 1)[-1] if "Fuentes y atribuciones" in text else ""
    for word in ("OpenStreetMap", "XposedOrNot", "CIRCL", "ODbL"):
        assert word not in tail
