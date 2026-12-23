"""F6c · E1 (ADR 0018): `GET /api/catalog/entity-details` junta los datos por tipo de los paquetes
cargados y activados, con herencia; y `GET /api/transforms` dice si el usuario tiene la clave."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.transform_models import PackageState, TransformSettings
from rastro_api.main import app
from tests.conftest import MakeClient
from tests.package_fixtures import upload, zip_of
from tests.transform_fixtures import demo_registry

DETAILS: list[dict[str, Any]] = [
    {
        "type": "rastro.DNSName",
        "facts": [
            {
                "id": "ips",
                "label": "Direcciones",
                "label_en": "Addresses",
                "neighbors": {"types": ["rastro.IPv4Address"], "labels": ["A"], "show": "list"},
                "format": "list",
                "from": ["demo.x.dns_to_ip"],
            }
        ],
    },
    {
        "type": "rastro.Domain",
        "facts": [
            {
                "id": "certs",
                "label": "Certificados",
                "label_en": "Certificates",
                "neighbors": {
                    "types": ["rastro.DNSName"],
                    "show": "min_max",
                    "property": "first_seen",
                    "property_max": "last_seen",
                },
                "format": "date",
                "from": ["demo.x.any", "demo.x.keyed"],
            },
            {
                "id": "owner",
                "label": "Titular",
                "label_en": "Owner",
                "property": ["owner", "registrant"],
                "format": "text",
                "from": ["demo.x.personal", "core.dns.domain_to_txt"],
            },
        ],
    },
]


@pytest.fixture
async def details_registry(tmp_path: Path) -> AsyncIterator[TransformRegistry]:
    old = app.state.transforms
    app.state.transforms = reg = demo_registry(tmp_path, details=DETAILS)
    yield reg
    app.state.transforms = old


async def _get(c: httpx.AsyncClient) -> dict[str, list[dict[str, Any]]]:
    r = await c.get("/api/catalog/entity-details")
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


async def test_needs_login(anon: httpx.AsyncClient, details_registry: TransformRegistry) -> None:
    assert (await anon.get("/api/catalog/entity-details")).status_code == 401


async def test_union_and_inheritance(
    make_user: MakeClient, details_registry: TransformRegistry
) -> None:
    out = await _get(await make_user("ana", "viewer"))
    assert [f["id"] for f in out["rastro.DNSName"] if f["package"] == "demo"] == ["ips"]
    # MXRecord y Domain heredan de DNSName: lo propio primero, luego lo del antepasado
    assert [f["id"] for f in out["rastro.MXRecord"] if f["package"] == "demo"] == ["ips"]
    assert [f["id"] for f in out["rastro.Domain"] if f["package"] == "demo"] == [
        "certs",
        "owner",
        "ips",
    ]
    demo = [f for f in out["rastro.Domain"] if f["package"] == "demo"]
    certs = demo[0]
    assert certs == {
        "package": "demo",
        "id": "certs",
        "label": "Certificados",
        "label_en": "Certificates",
        "neighbors": {
            "types": ["rastro.DNSName"],
            "show": "min_max",
            "property": "first_seen",
            "property_max": "last_seen",
        },
        "format": "date",
        "from": ["demo.x.any", "demo.x.keyed"],
    }
    owner = demo[1]
    assert owner["property"] == ["owner", "registrant"] and "neighbors" not in owner
    assert owner["from"] == ["demo.x.personal", "core.dns.domain_to_txt"]
    assert "rastro.IPv4Address" not in out or all(
        f["package"] != "demo" for f in out["rastro.IPv4Address"]
    )


async def test_disabled_transform_and_package(
    make_user: MakeClient, details_registry: TransformRegistry
) -> None:
    ana = await make_user("ana")
    async with AsyncSession(get_engine()) as db:
        db.add(TransformSettings(transform_id="demo.x.any", enabled=False, settings={}))
        db.add(PackageState(id="core", enabled=False))
        await db.commit()
    domain = {f["id"]: f for f in (await _get(ana))["rastro.Domain"] if f["package"] == "demo"}
    assert domain["certs"]["from"] == ["demo.x.keyed"]
    assert domain["owner"]["from"] == ["demo.x.personal"]  # core apagado: su transform fuera
    async with AsyncSession(get_engine()) as db:
        db.add(PackageState(id="demo", enabled=False))
        await db.commit()
    out = await _get(ana)
    assert all(f["package"] != "demo" for facts in out.values() for f in facts)


async def test_has_api_key_in_listing(
    admin: httpx.AsyncClient, make_user: MakeClient, details_registry: TransformRegistry
) -> None:
    ana = await make_user("ana")

    async def flags() -> dict[str, tuple[bool, str | None]]:
        r = await ana.get("/api/transforms", params={"type": "rastro.Domain"})
        assert r.status_code == 200, r.text
        return {t["id"]: (t["has_api_key"], t["optional_api_key"]) for t in r.json()}

    before = await flags()
    assert before["demo.x.keyed"][0] is False and before["demo.x.optkey"] == (False, "demokey")
    assert before["demo.x.personal"][0] is False  # no pide clave
    r = await ana.put("/api/me/api-keys", json={"source_id": "demokey", "secret": "s" * 20})
    assert r.status_code == 200, r.text
    mine = await flags()
    assert mine["demo.x.keyed"][0] is True and mine["demo.x.optkey"][0] is True
    assert mine["demo.x.personal"][0] is False
    # la de otro usuario no cuenta; la de la organización, sí
    beto = await make_user("beto")
    r = await beto.get("/api/transforms", params={"type": "rastro.Domain"})
    assert {t["id"]: t["has_api_key"] for t in r.json()}["demo.x.keyed"] is False
    r = await admin.put("/api/admin/api-keys", json={"source_id": "demokey", "secret": "o" * 20})
    assert r.status_code == 200, r.text
    r = await beto.get("/api/transforms", params={"type": "rastro.Domain"})
    assert {t["id"]: t["has_api_key"] for t in r.json()}["demo.x.keyed"] is True


async def test_installable_package_with_details_is_rejected(admin: httpx.AsyncClient) -> None:
    details = [{"type": "acme.Widget", "facts": [DETAILS[1]["facts"][1] | {"from": []}]}]
    r = await upload(admin, zip_of(entity_details=details), accept_terms=True)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "package_invalid" and "entity_details" in r.text
    ok = await upload(admin, zip_of(), accept_terms=True)
    assert ok.status_code == 201, ok.text
