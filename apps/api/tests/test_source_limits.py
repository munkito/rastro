"""Límites por fuente (F6b-1 D4 y D6): cubos y cuota compartidos por todos los transforms de una
fuente, semáforo, 429/402 → `QuotaExhausted` sin reintentar, User-Agent con contacto, y el error de
job `source_quota` con `retry_after` en la API y en el WebSocket."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from rastro_api.core.transforms import http as http_mod
from rastro_api.core.transforms.http import SafeClient
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.source_limits import (
    ContactEmailMissing,
    DailyQuotaExhausted,
    SourceGate,
    SourceInfo,
    quota_message,
    seconds_to_midnight,
    user_agent_for,
)
from rastro_api.main import app
from rastro_api.settings import get_settings
from rastro_sdk.errors import QuotaExhausted
from rastro_worker.execute import run_transform
from tests.conftest import Client
from tests.dataset_fixtures import transforms_in
from tests.test_worker_execute import collect, ctx, launch


@pytest.fixture(autouse=True)
def fast_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []

    async def fake(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(http_mod, "_sleep", fake)
    return slept


def _src(key: str, **kw: Any) -> SourceInfo:
    pkg, sid = key.split(".")
    return SourceInfo(key=key, id=sid, package=pkg, **kw)


def _client(src: SourceInfo, **kw: Any) -> SafeClient:
    return SafeClient(gate=SourceGate(src, app.state.redis), **kw)


async def test_two_clients_share_bucket(fast_sleep: list[float], clean: None) -> None:
    src = _src("t1.shared", rate_limits=("1/m",))
    with respx.mock() as mock:
        mock.get("https://a.example/").respond(200)
        async with _client(src) as a, _client(src) as b:
            await a.get("https://a.example/")
            await b.get("https://a.example/")
    assert fast_sleep and fast_sleep[0] == pytest.approx(60, abs=1)


async def test_daily_quota_shared_and_no_request(clean: None) -> None:
    src = _src("t2.quota", daily_quota=2)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get("https://a.example/").respond(200)
        async with _client(src) as a, _client(src) as b:
            await a.get("https://a.example/")
            await b.get("https://a.example/")
            with pytest.raises(DailyQuotaExhausted) as info:
                await a.get("https://a.example/")
    assert route.call_count == 2
    assert 0 < (info.value.retry_after or 0) <= 86400
    assert quota_message(info.value)[0] == "cuota agotada en t2.quota; vuelve a probar mañana"


async def test_429_retry_after_raises_without_retry(clean: None) -> None:
    with respx.mock() as mock:
        route = mock.get("https://a.example/").respond(429, headers={"Retry-After": "120"})
        async with _client(_src("t3.src")) as a:
            with pytest.raises(QuotaExhausted) as info:
                await a.get("https://a.example/")
    assert route.call_count == 1 and info.value.retry_after == 120
    msg, wait = quota_message(info.value)
    assert msg == "cuota agotada en t3.src; vuelve a probar en 2 min" and wait == 120


async def test_402_with_mnemonic_millis(clean: None) -> None:
    with respx.mock() as mock:
        mock.get("https://a.example/").respond(402, json={"millisUntilResourcesAvailable": 30500})
        async with _client(_src("t4.src")) as a:
            with pytest.raises(QuotaExhausted) as info:
                await a.get("https://a.example/")
    assert info.value.retry_after == pytest.approx(30.5)


async def test_without_gate_429_still_retries(clean: None) -> None:
    with respx.mock() as mock:
        route = mock.get("https://a.example/").mock(
            side_effect=[httpx.Response(429), httpx.Response(200)]
        )
        async with SafeClient() as a:
            assert (await a.get("https://a.example/")).status_code == 200
    assert route.call_count == 2


async def test_concurrency_semaphore(clean: None) -> None:
    src = _src("t5.src", concurrency=1)
    running = peak = 0

    async def slow(request: httpx.Request) -> httpx.Response:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.05)
        running -= 1
        return httpx.Response(200)

    with respx.mock() as mock:
        mock.get("https://a.example/").mock(side_effect=slow)
        async with _client(src) as a:
            await asyncio.gather(*(a.get("https://a.example/") for _ in range(4)))
    assert peak == 1


def test_contact_user_agent_rules() -> None:
    contact = _src("t6.sec", user_agent="contact")
    assert user_agent_for(_src("t6.x"), None) is None
    assert (
        user_agent_for(contact, "a@b.es")
        == "Rastro/0.1 (+https://github.com/munkito/rastro; a@b.es)"
    )
    with pytest.raises(ContactEmailMissing, match=r"t6\.sec"):
        user_agent_for(contact, None)


def test_seconds_to_midnight() -> None:
    assert seconds_to_midnight(datetime(2026, 1, 1, 23, 59, tzinfo=UTC)) == 60


# ---------------------------------------------------------------- job del worker


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[TransformRegistry]:
    old = app.state.transforms
    app.state.transforms = r = transforms_in(tmp_path / "plugins")
    yield r
    app.state.transforms = old


@pytest.fixture
def contact(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None] | None:
    monkeypatch.setattr(get_settings(), "contact_email_raw", "osint@ejemplo.es")
    return None


async def test_job_source_quota_error(admin: Client, reg: TransformRegistry) -> None:
    _, run = await launch(admin, "dtest.cuota.get", ("rastro.Domain", "ejemplo.com"))
    drain, events = await collect(run["id"])
    with respx.mock() as mock:
        mock.get("https://cuota.example/ejemplo.com").respond(429, headers={"Retry-After": "120"})
        assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "error"
    await drain()
    job = (await admin.get(f"/api/runs/{run['id']}")).json()["jobs"][0]
    assert job["error_code"] == "source_quota" and job["retry_after"] == 120
    assert job["error"] == "cuota agotada en dtest.cuota; vuelve a probar en 2 min"
    ev = next(e for e in events if e["type"] == "job" and e["status"] == "error")
    assert ev["error_code"] == "source_quota" and ev["retry_after"] == 120


async def test_two_transforms_share_daily_quota(admin: Client, reg: TransformRegistry) -> None:
    errors = []
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(url__startswith="https://cuota.example/").respond(200)
        for value in ("a.com", "b.com", "c.com"):
            _, run = await launch(admin, "dtest.cuota.get", ("rastro.Domain", value))
            await run_transform(ctx(reg), run["jobs"][0]["id"])
            errors.append((await admin.get(f"/api/runs/{run['id']}")).json()["jobs"][0])
    assert route.call_count == 2
    assert [j["error_code"] for j in errors] == [None, None, "source_quota"]
    assert "mañana" in errors[2]["error"]


async def test_contact_source_without_email_fails_before_request(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "contact_email_raw", "")
    _, run = await launch(admin, "dtest.sec.get", ("rastro.Domain", "ejemplo.com"))
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get("https://sec.example/q").respond(200)
        assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "error"
    assert route.call_count == 0
    job = (await admin.get(f"/api/runs/{run['id']}")).json()["jobs"][0]
    assert job["error"] == (
        "falta RASTRO_CONTACT_EMAIL: la fuente dtest.sec exige un User-Agent con contacto"
    )
    assert job["error_code"] is None


async def test_contact_source_sends_contact_user_agent(
    admin: Client, reg: TransformRegistry, contact: None
) -> None:
    _, run = await launch(admin, "dtest.sec.get", ("rastro.Domain", "ejemplo.com"))
    with respx.mock() as mock:
        mock.get("https://sec.example/q").respond(200)
        assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "done"
    listed = (await admin.get("/api/transforms", params={"type": "rastro.Domain"})).json()
    card = next(t for t in listed if t["id"] == "dtest.sec.get")
    assert card["contact_email_required"] is True and card["contact_email_missing"] is False
    other = next(t for t in listed if t["id"] == "dtest.cuota.get")
    assert other["contact_email_required"] is False
    assert card["source_info"] == {"id": "dtest.sec", "license": "CC0", "attribution": None}
    adm = (await admin.get("/api/admin/transforms")).json()["transforms"]
    assert next(t for t in adm if t["id"] == "dtest.sec.get")["contact_email_required"] is True
