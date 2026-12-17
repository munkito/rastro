"""GET /api/catalog/entity-types y /api/catalog/icons/{type_id}.svg."""

import httpx
import pytest

from tests.conftest import MakeClient

MX = "rastro.MXRecord"
KEYS = {
    "id", "display_name", "display_name_en", "category", "base", "ancestors", "value_property",
    "display_property", "normalizer", "properties", "sample_value", "regex_detect",
    "detect_priority", "icon",
}  # fmt: skip


async def test_requires_login(anon: httpx.AsyncClient) -> None:
    assert (await anon.get("/api/catalog/entity-types")).status_code == 401
    assert (await anon.get(f"/api/catalog/icons/{MX}.svg")).status_code == 401


async def test_entity_types_payload(admin: httpx.AsyncClient) -> None:
    r = await admin.get("/api/catalog/entity-types")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["etag"] == f'"{r.json()["version"]}"'
    assert "no-cache" in r.headers["cache-control"]
    types = {t["id"]: t for t in r.json()["types"]}
    assert len(types) >= 40
    mx = types[MX]
    assert mx["ancestors"] == ["rastro.DNSName", "rastro.Unknown"]
    assert mx["base"] == "rastro.DNSName" and mx["category"] == "infrastructure"
    assert mx["icon"] == MX and mx["normalizer"] == "domain"
    assert {"fqdn", "priority"} <= {p["name"] for p in mx["properties"]}
    assert types["rastro.Unknown"]["ancestors"] == [] and types["rastro.Unknown"]["base"] is None
    assert all(set(t) == KEYS for t in types.values())


async def test_etag_revalidation(admin: httpx.AsyncClient) -> None:
    etag = (await admin.get("/api/catalog/entity-types")).headers["etag"]
    for header in (etag, f"W/{etag}", f'"otra", {etag}', "*"):
        r = await admin.get("/api/catalog/entity-types", headers={"If-None-Match": header})
        assert r.status_code == 304, header
        assert r.content == b"" and r.headers["etag"] == etag
    for header in ('"obsoleto"', "sin-comillas", ""):
        r = await admin.get("/api/catalog/entity-types", headers={"If-None-Match": header})
        assert r.status_code == 200, header


async def test_any_role_can_read(make_user: MakeClient) -> None:
    viewer = await make_user("lector", "viewer")
    assert (await viewer.get("/api/catalog/entity-types")).status_code == 200
    assert (await viewer.get(f"/api/catalog/icons/{MX}.svg")).status_code == 200


async def test_icon_is_served_safely(admin: httpx.AsyncClient) -> None:
    r = await admin.get(f"/api/catalog/icons/{MX}.svg")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/svg+xml"
    assert r.headers["cache-control"] == "public, max-age=86400"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert b"<svg" in r.content


async def test_every_type_has_a_servable_icon(admin: httpx.AsyncClient) -> None:
    ids = [t["id"] for t in (await admin.get("/api/catalog/entity-types")).json()["types"]]
    for type_id in ids:
        r = await admin.get(f"/api/catalog/icons/{type_id}.svg")
        assert r.status_code == 200, type_id


@pytest.mark.parametrize(
    "type_id",
    ["rastro.Nada", "..%2F..%2Fetc%2Fpasswd", "%2e%2e%2fpackage", "rastro.MXRecord%00", "x" * 5000],
)
async def test_unknown_icon_is_404(admin: httpx.AsyncClient, type_id: str) -> None:
    r = await admin.get(f"/api/catalog/icons/{type_id}.svg")
    assert r.status_code == 404


async def test_catalog_is_read_only(admin: httpx.AsyncClient) -> None:
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        r = await admin.request(method, "/api/catalog/entity-types", json={})
        assert r.status_code == 405, method
