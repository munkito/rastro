"""Adversarial F6b-1 (conjuntos de datos): administración `/api/admin/datasets` (F6b1-10).

Ataca permisos por rol, CSRF, validación de settings, límite de una actualización por minuto,
conjunto apagado, conjunto en ejecución, «Vaciar» y la auditoría. Escrita a ciegas desde
REQUIREMENTS.md y docs/api/F6b-1.md."""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.core.datasets.registry import load_dataset_registry
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset
from tests.conftest import ADMIN, login
from tests.dataset_fixtures import wipe_datasets

BASE = "/api/admin/datasets"
TOR = "infra.tor_exits"
BORME = "registries.borme"
SEC = "registries.sec_tickers"
ROUTES: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", BASE, None),
    ("GET", f"{BASE}/{TOR}", None),
    ("POST", f"{BASE}/{TOR}/refresh", None),
    ("POST", f"{BASE}/{TOR}/clear", None),
    ("PATCH", f"{BASE}/{BORME}", {"enabled": True}),
]
Make = Callable[..., Awaitable[httpx.AsyncClient]]


@pytest.fixture(autouse=True)
async def _wiped(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    yield
    await wipe_datasets()


async def set_row(dataset_id: str, **values: Any) -> None:
    async with AsyncSession(get_engine()) as db:
        registry = load_dataset_registry(default_plugins_dir())
        await registry.sync_rows(db)
        await db.commit()
        row = await db.get(Dataset, dataset_id)
        assert row is not None
        for k, v in values.items():
            setattr(row, k, v)
        await db.commit()


def dataset_actions(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [e for e in entries if str(e["action"]).startswith("dataset.")]


@pytest.mark.parametrize("role", ["analyst", "viewer", "auditor"])
@pytest.mark.parametrize(("method", "url", "body"), ROUTES)
async def test_non_admin_roles_get_403_and_no_side_effect(
    role: str, method: str, url: str, body: Any, make_user: Make, audit_log: Any
) -> None:
    """F6b1-10: solo `admin`; otro rol recibe 403 y no deja rastro de `dataset.*`."""
    c = await make_user(f"u_{role}", role)
    r = await c.request(method, url, json=body)
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "forbidden"
    assert dataset_actions(await audit_log()) == []


@pytest.mark.parametrize(("method", "url", "body"), ROUTES)
async def test_anonymous_gets_401(
    anon: httpx.AsyncClient, method: str, url: str, body: Any
) -> None:
    """F6b1-10: sin sesión, 401 not_authenticated."""
    r = await anon.request(method, url, json=body)
    assert r.status_code == 401, r.text
    assert r.json()["detail"] == "not_authenticated"


@pytest.mark.parametrize(
    ("method", "url", "body"), [r for r in ROUTES if r[0] in ("POST", "PATCH")]
)
async def test_writes_without_csrf_are_403_even_for_admin(
    method: str, url: str, body: Any, audit_log: Any
) -> None:
    """F6b1-10: POST/PATCH sin `X-Rastro-CSRF` dan 403 csrf y no cambian nada."""
    c = await login(*ADMIN)
    c.headers.pop("X-Rastro-CSRF", None)
    r = await c.request(method, url, json=body)
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "csrf"
    assert dataset_actions(await audit_log()) == []


async def test_csrf_header_with_wrong_value_is_rejected(audit_log: Any) -> None:
    """F6b1-10: un valor de CSRF que no sea «1» tampoco vale."""
    c = await login(*ADMIN)
    r = await c.post(f"{BASE}/{TOR}/clear", headers={"X-Rastro-CSRF": "0"})
    assert r.status_code == 403, r.text
    assert dataset_actions(await audit_log()) == []


async def test_list_shape_and_get_unknown(admin: httpx.AsyncClient) -> None:
    """F6b1-10: la lista trae el estado; un id con forma válida pero inexistente da 404."""
    body = (await admin.get(BASE)).json()
    ids = [i["id"] for i in body["items"]]
    assert ids == sorted(ids, key=lambda i: (i.split(".")[0], i)) and TOR in ids
    assert {"datasets_enabled", "contact_email"} <= body.keys()
    r = await admin.get(f"{BASE}/nada.inexistente")
    assert (r.status_code, r.json()["detail"]) == (404, "not_found")


@pytest.mark.parametrize(
    "bad",
    ["INFRA.tor", "infra", "infra.", "1infra.tor", "infra.tor.x", "infra.t-or", "a" * 40 + ".b"],
)
async def test_malformed_ids_are_422(admin: httpx.AsyncClient, bad: str) -> None:
    """F6b1-10: un id con otra forma que `paquete.nombre` da 422 en todas las rutas."""
    for method, suffix in (("GET", ""), ("POST", "/refresh"), ("POST", "/clear")):
        r = await admin.request(method, f"{BASE}/{bad}{suffix}")
        assert r.status_code == 422, (method, bad, r.status_code)


async def test_traversal_ids_never_500(admin: httpx.AsyncClient) -> None:
    """F6b1-10: ids con barras, puntos o nulos no rompen el servidor."""
    for bad in ("..%2f..%2fetc", "infra.tor%00", "infra.tor%0a", "%E2%80%AEinfra.tor"):
        r = await admin.get(f"{BASE}/{bad}")
        assert r.status_code in (404, 422), (bad, r.status_code)


async def test_refresh_twice_is_429_with_retry_after(
    admin: httpx.AsyncClient, audit_log: Any
) -> None:
    """F6b1-10: la segunda petición del minuto da 429 refresh_too_soon con retry_after 1-60."""
    first = await admin.post(f"{BASE}/{TOR}/refresh")
    assert (first.status_code, first.json()) == (202, {"queued": True})
    second = await admin.post(f"{BASE}/{TOR}/refresh")
    assert second.status_code == 429
    body = second.json()
    assert body["detail"] == "refresh_too_soon" and isinstance(body["retry_after"], int)
    assert 1 <= body["retry_after"] <= 60
    acts = [e["action"] for e in dataset_actions(await audit_log())]
    assert acts.count("dataset.refresh_requested") == 1  # la rechazada no se audita como pedida


async def test_refresh_limit_is_per_dataset(admin: httpx.AsyncClient) -> None:
    """F6b1-10: el límite de un minuto es por conjunto, no global."""
    assert (await admin.post(f"{BASE}/{TOR}/refresh")).status_code == 202
    other = await admin.post(f"{BASE}/vulns.kev/refresh")
    assert other.status_code == 202, other.text


async def test_refresh_of_switched_off_dataset_is_409_dataset_off(admin: httpx.AsyncClient) -> None:
    """F6b1-10: un conjunto con interruptor propio apagado no se actualiza (409 dataset_off)."""
    r = await admin.post(f"{BASE}/{BORME}/refresh")
    assert r.status_code == 409
    assert r.json() == {"detail": "dataset_off", "reason": "switched_off"}


async def test_off_wins_over_too_soon(admin: httpx.AsyncClient) -> None:
    """F6b1-10: repetir sobre un conjunto apagado sigue dando 409 dataset_off, nunca 429."""
    for _ in range(3):
        assert (await admin.post(f"{BASE}/{BORME}/refresh")).json()["detail"] == "dataset_off"


async def test_refresh_while_running_is_409_and_does_not_queue(
    admin: httpx.AsyncClient, audit_log: Any
) -> None:
    """F6b1-10: «Actualizar ahora» con el conjunto corriendo da 409 dataset_running."""
    await set_row(TOR, status="running")
    r = await admin.post(f"{BASE}/{TOR}/refresh")
    assert (r.status_code, r.json()["detail"]) == (409, "dataset_running")
    assert "dataset.refresh_requested" not in [e["action"] for e in await audit_log()]


async def test_clear_while_running_is_409(admin: httpx.AsyncClient) -> None:
    """F6b1-10: «Vaciar» mientras corre una actualización da 409 dataset_running."""
    await set_row(TOR, status="running")
    r = await admin.post(f"{BASE}/{TOR}/clear")
    assert (r.status_code, r.json()["detail"]) == (409, "dataset_running")


async def test_refresh_requires_contact_email_when_source_wants_it(
    admin: httpx.AsyncClient,
) -> None:
    """F6b1-11/10: sin RASTRO_CONTACT_EMAIL, la fuente con `user_agent: contact` da 409."""
    listing = (await admin.get(BASE)).json()
    if listing["contact_email"]["set"]:
        pytest.skip("la instalación de pruebas tiene RASTRO_CONTACT_EMAIL")
    r = await admin.post(f"{BASE}/{SEC}/refresh")
    assert (r.status_code, r.json()["detail"]) == (409, "contact_email_missing")


async def test_clear_empty_dataset_is_200_zero_and_audited(
    admin: httpx.AsyncClient, audit_log: Any
) -> None:
    """F6b1-10: vaciar un conjunto sin datos es idempotente (cleared 0) y queda auditado."""
    for _ in range(2):
        r = await admin.post(f"{BASE}/{TOR}/clear")
        assert (r.status_code, r.json()) == (200, {"cleared": 0})
    got = (await admin.get(f"{BASE}/{TOR}")).json()
    assert got["state"] == "never" and got["records"] == 0
    entries = [e for e in await audit_log() if e["action"] == "dataset.cleared"]
    assert len(entries) == 2 and entries[0]["target"] == TOR
    assert entries[0]["details"].get("records") == 0
