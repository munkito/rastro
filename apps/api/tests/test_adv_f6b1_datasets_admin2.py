"""Adversarial F6b-1 (conjuntos de datos): settings, interruptor y «Vaciar» con datos (F6b1-10).

Escrita a ciegas desde REQUIREMENTS.md y docs/api/F6b-1.md."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.core.datasets.registry import load_dataset_registry
from tests.dataset_fixtures import wipe_datasets
from tests.dataset_plugins import load

BASE = "/api/admin/datasets"
TOR = "infra.tor_exits"
BORME = "registries.borme"
TOR_URL = "https://check.torproject.org/torbulkexitlist"
LIST = b"185.220.101.1\n185.220.101.2\n185.220.101.3\n"


@pytest.fixture(autouse=True)
async def _wiped(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    yield
    await wipe_datasets()


def acts(entries: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    return [e for e in entries if e["action"] == name]


async def test_clear_deletes_records_and_leaves_never(
    admin: httpx.AsyncClient, tmp_path: Path, audit_log: Any
) -> None:
    """F6b1-10: vaciar borra todos los registros, cuenta N y deja el estado en `never`."""
    registry = load_dataset_registry(default_plugins_dir())
    with respx.mock() as mock:
        mock.get(TOR_URL).respond(200, content=LIST)
        await load(registry, tmp_path, TOR)
    before = (await admin.get(f"{BASE}/{TOR}")).json()
    assert before["records"] == 3 and before["state"] in ("ok", "stale")
    r = await admin.post(f"{BASE}/{TOR}/clear")
    assert (r.status_code, r.json()) == (200, {"cleared": 3})
    after = (await admin.get(f"{BASE}/{TOR}")).json()
    assert after["state"] == "never" and after["records"] == 0
    entry = acts(await audit_log(), "dataset.cleared")[0]
    assert entry["details"].get("records") == 3
    assert "185.220" not in str(entry)  # sin valores de registros en la auditoría


async def test_patch_enabled_on_non_switchable_is_422(admin: httpx.AsyncClient) -> None:
    """F6b1-10: `enabled` solo si `switch`; si no, 422 not_switchable y sin cambio."""
    r = await admin.patch(f"{BASE}/{TOR}", json={"enabled": False})
    assert (r.status_code, r.json()["detail"]) == (422, "not_switchable")
    assert (await admin.get(f"{BASE}/{TOR}")).json()["enabled"] is True


async def test_patch_enabled_toggles_and_audits_from_to(
    admin: httpx.AsyncClient, audit_log: Any
) -> None:
    """F6b1-10: encender y apagar un conjunto con interruptor se audita con from/to."""
    on = await admin.patch(f"{BASE}/{BORME}", json={"enabled": True})
    assert on.status_code == 200 and on.json()["enabled"] is True
    off = await admin.patch(f"{BASE}/{BORME}", json={"enabled": False})
    assert off.json()["enabled"] is False and off.json()["state"] == "off"
    got = acts(await audit_log(), "dataset.enabled_changed")
    assert len(got) == 2
    assert {(e["details"]["from"], e["details"]["to"]) for e in got} == {
        (False, True),
        (True, False),
    }


@pytest.mark.parametrize("value", ["yes", 1, 0, [], {}, "true"])
async def test_patch_enabled_non_boolean_is_422(admin: httpx.AsyncClient, value: Any) -> None:
    """F6b1-10: `enabled` solo admite booleanos."""
    r = await admin.patch(f"{BASE}/{BORME}", json={"enabled": value})
    assert r.status_code == 422, r.text
    assert (await admin.get(f"{BASE}/{BORME}")).json()["enabled"] is False


@pytest.mark.parametrize("value", ["90", 90.5, True, False, None, [90], {"a": 1}, 9.9e99])
async def test_patch_setting_wrong_type_is_422_invalid_setting(
    admin: httpx.AsyncClient, value: Any
) -> None:
    """F6b1-10: un `integer` no acepta texto, bool, float, null, listas ni objetos."""
    r = await admin.patch(f"{BASE}/{BORME}", json={"settings": {"backfill_days": value}})
    assert r.status_code == 422, r.text
    assert r.json() == {"detail": "invalid_setting", "setting": "backfill_days"}
    cur = (await admin.get(f"{BASE}/{BORME}")).json()["settings"][0]
    assert cur["value"] == 90


async def test_patch_unknown_setting_is_422_and_nothing_applied(
    admin: httpx.AsyncClient, audit_log: Any
) -> None:
    """F6b1-10: clave no declarada: 422 y tampoco se aplican las válidas de la petición."""
    r = await admin.patch(
        f"{BASE}/{BORME}", json={"settings": {"backfill_days": 30, "__proto__": 1}}
    )
    assert r.status_code == 422 and r.json()["setting"] == "__proto__"
    assert (await admin.get(f"{BASE}/{BORME}")).json()["settings"][0]["value"] == 90
    assert acts(await audit_log(), "dataset.settings_changed") == []


async def test_patch_valid_setting_merges_and_audits_names_only(
    admin: httpx.AsyncClient, audit_log: Any
) -> None:
    """F6b1-10: un valor válido se guarda; la auditoría lleva el nombre, no el valor."""
    r = await admin.patch(f"{BASE}/{BORME}", json={"settings": {"backfill_days": 31337}})
    assert r.status_code == 200 and r.json()["settings"][0]["value"] == 31337
    entry = acts(await audit_log(), "dataset.settings_changed")[0]
    assert "backfill_days" in str(entry["details"]) and "31337" not in str(entry["details"])


async def test_patch_extra_fields_are_422(admin: httpx.AsyncClient) -> None:
    """F6b1-10: un cuerpo con campos de más (también `id` o `records`) da 422."""
    for body in ({"records": 5}, {"enabled": True, "state": "ok"}, {"id": "x.y"}, {"foo": 1}):
        r = await admin.patch(f"{BASE}/{BORME}", json=body)
        assert r.status_code == 422, (body, r.text)


@pytest.mark.parametrize("body", [[], "texto", 5, None])
async def test_patch_non_object_body_is_422(admin: httpx.AsyncClient, body: Any) -> None:
    """F6b1-10: un cuerpo que no es un objeto JSON da 422, no 500."""
    r = await admin.patch(f"{BASE}/{BORME}", json=body)
    assert r.status_code == 422, r.text


async def test_patch_settings_must_be_object(admin: httpx.AsyncClient) -> None:
    """F6b1-10: `settings` que no es un objeto da 422."""
    for bad in ([], "x", 3):
        r = await admin.patch(f"{BASE}/{BORME}", json={"settings": bad})
        assert r.status_code == 422, (bad, r.text)


async def test_patch_unknown_dataset_is_404_and_malformed_422(admin: httpx.AsyncClient) -> None:
    """F6b1-10: PATCH sobre id inexistente 404; con forma inválida 422."""
    assert (await admin.patch(f"{BASE}/nada.nada", json={"enabled": True})).status_code in (
        404,
        422,
    )
    assert (await admin.patch(f"{BASE}/NADA", json={"enabled": True})).status_code == 422
