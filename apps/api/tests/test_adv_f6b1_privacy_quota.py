"""F6b1-13: cubo y cuota diaria compartidos por fuente; 429/402 como `source_quota` con
`retry_after` visible en GET /api/runs/{id} y sin reintentos."""

# ruff: noqa: E501

import time
from typing import Any

import httpx
import pytest

from rastro_api.main import app
from tests.conftest import Client
from tests.f6b1_privacy_support import (
    CONTACT,
    dump,
    execute,
    launch,
    ok_json,
    run_once,
    set_contact,
    upstream,
)

NOM = "geo.nominatim.address_to_location"
NOM2 = "geo.nominatim.location_to_address"
GEO = [{"lat": "40.4", "lon": "-3.7", "display_name": "X"}]


@pytest.fixture(autouse=True)
def _contact(monkeypatch: pytest.MonkeyPatch) -> None:
    set_contact(monkeypatch, CONTACT)


def limited(status: int, **headers: str) -> Any:
    return lambda _r: httpx.Response(status, json={"error": "limit"}, headers=headers)


async def test_two_transforms_of_one_source_share_the_rate_bucket(admin: Client) -> None:
    """F6b1-13/25: Nominatim da 1/s a toda la instalación aunque sean dos transforms."""
    stamps: list[float] = []

    def handle(_r: httpx.Request) -> httpx.Response:
        stamps.append(time.monotonic())
        return httpx.Response(200, json=GEO)

    _, run1 = await launch(admin, NOM)
    _, run2 = await launch(admin, NOM2)
    with upstream(handle):
        await execute(admin, run1)
        await execute(admin, run2)
    assert len(stamps) == 2
    assert stamps[1] - stamps[0] >= 0.8, stamps


async def test_daily_quota_is_shared_between_transforms(admin: Client) -> None:
    """F6b1-13: la cuota diaria es de la fuente `source:infra.mnemonic`: agotada por un
    transform, el otro también da `source_quota` sin hacer petición."""
    _, job, _, _ = await run_once(admin, "infra.mnemonic.dns_history", ok_json({"data": []}))
    assert job["status"] == "done", job
    keys = [k for k in await app.state.redis.keys("*") if b"source:infra.mnemonic" in k]
    assert keys, "no hay contador Redis con la clave source:infra.mnemonic"
    for k in keys:
        if await app.state.redis.type(k) == b"string":
            await app.state.redis.set(k, 1000)
    _, job, _, seen = await run_once(admin, "infra.mnemonic.ip_history", ok_json({"data": []}))
    assert seen.count == 0
    assert job["status"] == "error" and job["error_code"] == "source_quota", job
    assert isinstance(job["retry_after"], int) and 0 < job["retry_after"] <= 86400
    assert "mañana" in job["error"]


async def test_greynoise_own_daily_quota_of_ten(admin: Client) -> None:
    """F6b1-18: GreyNoise sin clave tiene 10 consultas al día; la 11.ª no sale a la red."""
    for i in range(10):
        _, job, _, seen = await run_once(admin, "infra.greynoise.ip", ok_json({"noise": False}))
        assert seen.count == 1 and job["error_code"] is None, (i, job)
    _, job, _, seen = await run_once(admin, "infra.greynoise.ip", ok_json({"noise": False}))
    assert seen.count == 0
    assert (job["status"], job["error_code"]) == ("error", "source_quota"), job
    assert "cuota agotada" in job["error"]


CASES = [
    ("breaches.xposedornot.email", 120),
    (NOM, 30),
    (NOM2, 31),
    ("infra.mnemonic.ip_history", 45),
    ("infra.leakix.host", 60),
    ("registries.gleif.organization", 15),
    ("vulns.epss.cve", 7),
    ("vulns.osv.cve", 8),
    ("vulns.hashlookup.hash", 9),
]


@pytest.mark.parametrize(("tid", "wait"), CASES)
async def test_429_retry_after_becomes_source_quota(admin: Client, tid: str, wait: int) -> None:
    """F6b1-13: un 429 con `Retry-After` acaba en `source_quota` con ese tiempo, sin reintentos,
    y GET /api/runs/{id} lo expone."""
    _, run = await launch(admin, tid)
    with upstream(limited(429, **{"Retry-After": str(wait)})) as seen:
        await execute(admin, run)
    assert seen.count == 1, "reintentó tras un 429"
    got = (await admin.get(f"/api/runs/{run['id']}")).json()
    job = got["jobs"][0]
    assert job["status"] == "error" and job["error_code"] == "source_quota", job
    assert job["retry_after"] == wait
    assert "cuota agotada" in job["error"]


@pytest.mark.parametrize("tid", ["breaches.xposedornot.email", "infra.leakix.host", NOM])
async def test_402_without_time_is_source_quota_with_null_wait(admin: Client, tid: str) -> None:
    """F6b1-13: un 402 sin tiempo da `source_quota` con `retry_after: null`."""
    _, job, _, seen = await run_once(admin, tid, limited(402))
    assert seen.count == 1
    assert (job["status"], job["error_code"], job["retry_after"]) == ("error", "source_quota", None)


async def test_mnemonic_millis_until_resources_available(admin: Client) -> None:
    """F6b1-13/14: el tiempo de mnemonic viene de `millisUntilResourcesAvailable`."""
    body = {"responseCode": 402, "millisUntilResourcesAvailable": 90000}
    _, job, _, seen = await run_once(
        admin, "infra.mnemonic.dns_history", lambda _r: httpx.Response(402, json=body)
    )
    assert seen.count == 1
    assert job["error_code"] == "source_quota" and job["retry_after"] == 90, job


@pytest.mark.parametrize("bad", ["-5", "abc", "0", "99999999999", ""])
async def test_odd_retry_after_values_never_crash(admin: Client, bad: str) -> None:
    """Datos malformados: un `Retry-After` raro sigue dando `source_quota`, con espera nula o acotada."""
    _, job, _, _ = await run_once(
        admin, "breaches.xposedornot.email", limited(429, **{"Retry-After": bad})
    )
    assert job["error_code"] == "source_quota", job
    assert job["retry_after"] is None or 0 <= job["retry_after"] <= 7 * 86400


async def test_500_is_not_source_quota(admin: Client) -> None:
    """Un 5xx es un error corriente: sin `error_code` ni `retry_after`."""
    _, job, _, _ = await run_once(
        admin, "infra.leakix.host", lambda _r: httpx.Response(500, text="boom")
    )
    assert job["status"] == "error" and job["error_code"] is None and job["retry_after"] is None


async def test_xposedornot_daily_limit_of_100(admin: Client) -> None:
    """F6b1-26: con el contador de la fuente en 100, la siguiente consulta no sale a la red."""
    _, job, _, _ = await run_once(admin, "breaches.xposedornot.email", ok_json({}))
    keys = [k for k in await app.state.redis.keys("*") if b"source:breaches.xposedornot" in k]
    assert keys, f"sin contador de cuota para la fuente ({job})"
    for k in keys:
        if await app.state.redis.type(k) == b"string":
            await app.state.redis.set(k, 100)
    _, job, _, seen = await run_once(admin, "breaches.xposedornot.email", ok_json({}))
    assert seen.count == 0
    assert job["error_code"] == "source_quota" and "mañana" in job["error"], dump(job)


async def test_run_listing_exposes_quota_fields_even_when_null(admin: Client) -> None:
    """docs/api/F6b-1.md §4/§6: `error_code` y `retry_after` están siempre en cada job."""
    _, run = await launch(admin, "infra.leakix.host")
    got = (await admin.get(f"/api/runs/{run['id']}")).json()["jobs"][0]
    assert "error_code" in got and "retry_after" in got
    assert got["error_code"] is None and got["retry_after"] is None
