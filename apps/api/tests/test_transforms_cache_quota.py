"""Caché de resultados (F2-06) y cuotas diarias y mensuales (F2-07)."""

from datetime import UTC, datetime, timedelta

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms import cache, quota
from rastro_api.db.base import get_engine
from rastro_api.db.transform_models import TransformCache
from rastro_api.main import app
from rastro_sdk import OutEntity

CASE = "caso-1"
OUT = [OutEntity("rastro.IPv4Address", "192.0.2.1", link_label="A", properties={"ttl": 300})]


def test_la_clave_depende_de_todo_y_no_del_orden_de_los_settings() -> None:
    base = cache.cache_key("core.dns.a", "1.0.0", "ejemplo.com", {"a": 1, "b": "x"}, CASE)
    assert base == cache.cache_key("core.dns.a", "1.0.0", "ejemplo.com", {"b": "x", "a": 1}, CASE)
    assert len(base) == 64
    for other in [
        cache.cache_key("core.dns.b", "1.0.0", "ejemplo.com", {"a": 1, "b": "x"}, CASE),
        cache.cache_key("core.dns.a", "1.0.1", "ejemplo.com", {"a": 1, "b": "x"}, CASE),
        cache.cache_key("core.dns.a", "1.0.0", "ejemplo.org", {"a": 1, "b": "x"}, CASE),
        cache.cache_key("core.dns.a", "1.0.0", "ejemplo.com", {"a": 2, "b": "x"}, CASE),
        cache.cache_key("core.dns.a", "1.0.0", "ejemplo.com", {"a": 1, "b": "x"}, "otro-caso"),
    ]:
        assert other != base


def test_la_clave_distingue_tipo_y_propiedades() -> None:
    """F5: el LEI, el CIK o las coordenadas cambian lo que consulta la fuente."""
    args = ("core.dns.a", "1.0.0", "ejemplo.com", {}, CASE)
    base = cache.cache_key(*args, type_id="rastro.Company", properties={"lei": "A", "x": 1})
    assert base == cache.cache_key(*args, type_id="rastro.Company", properties={"x": 1, "lei": "A"})
    assert base != cache.cache_key(*args, type_id="rastro.Company", properties={"lei": "B", "x": 1})
    assert base != cache.cache_key(
        *args, type_id="rastro.Organization", properties={"lei": "A", "x": 1}
    )
    assert base != cache.cache_key(*args, type_id="rastro.Company")


def test_serializar_ida_y_vuelta() -> None:
    assert cache.loads(cache.dumps(OUT)) == OUT


async def test_acierta_dentro_del_ttl_y_falla_despues(started_app: None) -> None:
    now = datetime(2026, 12, 18, 12, tzinfo=UTC)
    async with AsyncSession(get_engine()) as db:
        await cache.put(db, "k" * 64, "core.dns.a", OUT, ttl=60, now=now)
        await db.commit()
        assert await cache.get(db, "k" * 64, now=now + timedelta(seconds=59)) == OUT
        assert await cache.get(db, "k" * 64, now=now + timedelta(seconds=61)) is None
        assert await cache.get(db, "z" * 64, now=now) is None


async def test_ttl_cero_no_guarda_y_put_sustituye(started_app: None) -> None:
    now = datetime(2026, 12, 18, 12, tzinfo=UTC)
    async with AsyncSession(get_engine()) as db:
        await cache.put(db, "a" * 64, "core.dns.a", OUT, ttl=0, now=now)
        assert await cache.get(db, "a" * 64, now=now) is None
        await cache.put(db, "b" * 64, "core.dns.a", OUT, ttl=60, now=now)
        await cache.put(db, "b" * 64, "core.dns.a", [], ttl=60, now=now)
        await db.commit()
        assert await cache.get(db, "b" * 64, now=now) == []
        assert await cache.purge_expired(db, now=now + timedelta(hours=1)) == 1


async def test_guarda_la_huella_de_las_respuestas_y_lee_lo_antiguo(started_app: None) -> None:
    now = datetime(2026, 12, 18, 12, tzinfo=UTC)
    raws = [{"sha256": "f" * 64, "url": "https://ejemplo.test/x"}]
    async with AsyncSession(get_engine()) as db:
        await cache.put(db, "r" * 64, "core.dns.a", OUT, ttl=60, now=now, raws=raws)
        # formato anterior: una lista de resultados sin huellas
        db.add(
            TransformCache(
                key="o" * 64,
                transform_id="core.dns.a",
                results=cache.dumps(OUT),
                created_at=now,
                expires_at=now + timedelta(seconds=60),
            )
        )
        await db.commit()
        assert await cache.get_entry(db, "r" * 64, now=now) == (OUT, raws)
        assert await cache.get_entry(db, "o" * 64, now=now) == (OUT, [])
        assert await cache.get(db, "r" * 64, now=now) == OUT


@pytest.fixture
def redis(started_app: None) -> Redis:
    r: Redis = app.state.redis
    return r


NOW = datetime(2026, 12, 18, 23, 59, tzinfo=UTC)


async def test_la_cuota_diaria_rechaza_al_superarla_sin_gastar(redis: Redis) -> None:
    for _ in range(3):
        await quota.consume(redis, "user:u:core.dns", daily=3, monthly=None, now=NOW)
    with pytest.raises(quota.QuotaExceeded) as exc:
        await quota.consume(redis, "user:u:core.dns", daily=3, monthly=None, now=NOW)
    assert exc.value.period == "day" and exc.value.limit == 3
    assert await quota.usage(redis, "user:u:core.dns", now=NOW) == {"day": 3, "month": 3}


async def test_un_lote_cuenta_entero_o_nada(redis: Redis) -> None:
    await quota.consume(redis, "s", daily=10, monthly=None, now=NOW, amount=8)
    with pytest.raises(quota.QuotaExceeded):
        await quota.consume(redis, "s", daily=10, monthly=None, now=NOW, amount=3)
    assert (await quota.usage(redis, "s", now=NOW))["day"] == 8


async def test_el_dia_siguiente_empieza_de_cero_pero_el_mes_sigue(redis: Redis) -> None:
    await quota.consume(redis, "s", daily=1, monthly=2, now=NOW)
    tomorrow = NOW + timedelta(minutes=2)  # 19/12
    await quota.consume(redis, "s", daily=1, monthly=2, now=tomorrow)
    with pytest.raises(quota.QuotaExceeded) as exc:
        await quota.consume(redis, "s", daily=1, monthly=2, now=tomorrow + timedelta(hours=1))
    assert exc.value.period == "day"
    with pytest.raises(quota.QuotaExceeded) as exc:
        await quota.consume(redis, "s", daily=5, monthly=2, now=tomorrow + timedelta(days=1))
    assert exc.value.period == "month"


async def test_los_contadores_caducan(redis: Redis) -> None:
    await quota.consume(redis, "s", daily=5, monthly=5, now=NOW)
    ttls = [await redis.ttl(k) for k in await redis.keys("quota:s:*")]
    assert len(ttls) == 2 and all(0 < t <= 32 * 86400 for t in ttls)


async def test_sin_limites_tambien_cuenta(redis: Redis) -> None:
    await quota.consume(redis, "s", daily=None, monthly=None, now=NOW, amount=4)
    assert await quota.usage(redis, "s", now=NOW) == {"day": 4, "month": 4}
