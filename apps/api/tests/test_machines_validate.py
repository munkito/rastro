"""Validación en vivo y disponibilidad de machines (F5-02, F5-06, F5-11; docs/api/F5.md
§1.3-§1.4)."""

from typing import Any

import pytest
from sqlalchemy import text

from rastro_api.db.base import get_engine
from tests.conftest import AuditReader, Client
from tests.machine_fixtures import (
    CUSTOM_YAML,
    SENSITIVE_YAML,
    analyst_client,
    custom_yaml,
    demo_machines,
)

pytestmark = pytest.mark.usefixtures("demo_machines")
__all__ = ["analyst_client", "demo_machines"]


async def validate(client: Client, yaml: str) -> dict[str, Any]:
    r = await client.post("/api/machines/validate", json={"yaml": yaml})
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def disable(admin: Client, transform_id: str) -> None:
    r = await admin.put(f"/api/admin/transforms/{transform_id}", json={"enabled": False})
    assert r.status_code == 200, r.text


async def test_validate_stores_nothing(analyst_client: Client, audit_log: AuditReader) -> None:
    body = await validate(analyst_client, CUSTOM_YAML)
    assert body == {
        "valid": True,
        "available": True,
        "problems": [],
        "confirm_steps": [],
        "disclaimers": [],
    }
    async with get_engine().connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM machines")) == 0
    assert [e for e in await audit_log() if e["action"].startswith("machine.")] == []


async def test_validate_reports_load_problems_with_line(analyst_client: Client) -> None:
    body = await validate(
        analyst_client, "display_name: x\ninput: rastro.Domain\nsteps:\n  - nope: 1\n"
    )
    assert body["valid"] is False and body["available"] is False
    assert body["problems"][0]["line"] == 4
    assert body["confirm_steps"] == [] and body["disclaimers"] == []
    big = await validate(analyst_client, "#" * (64 * 1024 + 1))
    assert [p["code"] for p in big["problems"]] == ["too_large"]


async def test_unknown_transform_is_invalid(analyst_client: Client) -> None:
    body = await validate(analyst_client, custom_yaml(run="demo.x.nope"))
    assert body["valid"] is False
    assert [p["code"] for p in body["problems"]] == ["unknown_transform"]


async def test_disabled_transform_saves_but_is_unavailable(
    analyst_client: Client, admin: Client
) -> None:
    await disable(admin, "demo.x.dns_to_ip")
    body = await validate(analyst_client, CUSTOM_YAML)
    assert body["valid"] is True and body["available"] is False
    assert [p["code"] for p in body["problems"]] == ["disabled_transform"]
    r = await analyst_client.post("/api/machines", json={"yaml": CUSTOM_YAML})
    assert r.status_code == 201
    saved = r.json()
    assert saved["available"] is False
    assert saved["unavailable"] == [{"transform": "demo.x.dns_to_ip", "code": "disabled_transform"}]
    listed = {m["ref"]: m for m in (await analyst_client.get("/api/machines")).json()}
    assert listed["demo.footprint"]["available"] is False  # la de paquete, también
    assert listed[saved["ref"]]["available"] is False


async def test_confirm_steps_and_disclaimers(analyst_client: Client) -> None:
    body = await validate(analyst_client, SENSITIVE_YAML)
    assert body["valid"] is True
    assert body["confirm_steps"] == [
        {
            "path": "steps/0/parallel/0",
            "transform": "demo.x.personal",
            "reasons": ["personal_data"],
        },
        {"path": "steps/0/parallel/1", "transform": "demo.x.keyed", "reasons": ["api_key"]},
    ]
    assert body["disclaimers"] == [
        {
            "transform": "demo.x.disclaimer",
            "text": "Acepto las condiciones de la fuente",
            "accepted": False,
        }
    ]
    # con clave propia, el transform de clave opcional también gasta cuota
    r = await analyst_client.put(
        "/api/me/api-keys", json={"source_id": "demokey", "secret": "s3cr3t-demo"}
    )
    assert r.status_code in (200, 204), r.text
    body = await validate(analyst_client, SENSITIVE_YAML)
    assert {"path": "steps/1", "transform": "demo.x.optkey", "reasons": ["api_key"]} in body[
        "confirm_steps"
    ]


async def test_detail_carries_problems_confirmations_and_yaml(analyst_client: Client) -> None:
    r = await analyst_client.post("/api/machines", json={"yaml": SENSITIVE_YAML})
    assert r.status_code == 201, r.text
    detail = (await analyst_client.get(f"/api/machines/{r.json()['ref']}")).json()
    assert detail["yaml"] == SENSITIVE_YAML and detail["problems"] == []
    assert len(detail["confirm_steps"]) == 2 and len(detail["disclaimers"]) == 1
    assert detail["steps"] == 4  # el parallel cuenta sus dos ramas


async def test_validate_body_shape(analyst_client: Client) -> None:
    r = await analyst_client.post("/api/machines/validate", json={"yaml": CUSTOM_YAML, "x": 1})
    assert r.status_code == 422
    r = await analyst_client.post("/api/machines/validate", json={})
    assert r.status_code == 422
