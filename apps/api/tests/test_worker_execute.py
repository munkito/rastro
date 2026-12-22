"""Job del worker: aplica, cachea, respeta timeout, cancelación, límite y no filtra la clave
(F2-04, F2-05, F2-06, F2-09)."""

import asyncio
import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.secrets import keys
from rastro_api.core.transforms.queue import channel
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import Entity
from rastro_api.main import app
from rastro_api.routers.common import master_key
from rastro_worker.execute import run_transform
from tests.conftest import Client
from tests.graph_api_helpers import state
from tests.test_transforms_runs_api import graph_with, start
from tests.transform_fixtures import demo_registry

SECRET = "DEMOKEY-SECRETO-123"


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[TransformRegistry]:
    old = app.state.transforms
    app.state.transforms = r = demo_registry(tmp_path)
    yield r
    app.state.transforms = old


def ctx(reg: TransformRegistry) -> dict[str, Any]:
    return {
        "redis": app.state.redis,
        "registry": reg,
        "catalog": app.state.catalog,
        "master": master_key(),
        "allow": (),
    }


async def launch(
    admin: Client, tid: str, *items: tuple[str, str], **kw: Any
) -> tuple[str, dict[str, Any]]:
    _, gid, ids = await graph_with(admin, *items)
    r = await start(admin, gid, tid, ids, **kw)
    assert r.status_code == 202, r.text
    return gid, r.json()


async def collect(run_id: str) -> tuple[Any, list[dict[str, Any]]]:
    sub = app.state.redis.pubsub()
    await sub.subscribe(channel(run_id))
    events: list[dict[str, Any]] = []

    async def drain() -> None:
        for _ in range(50):
            m = await sub.get_message(ignore_subscribe_messages=True, timeout=0.05)
            if m is not None:
                events.append(json.loads(m["data"]))
        await sub.aclose()

    return drain, events


async def test_aplica_publica_y_termina(admin: Client, reg: TransformRegistry) -> None:
    gid, run = await launch(
        admin, "demo.x.dns_to_ip", ("rastro.DNSName", "www.ejemplo.com"), settings={"n": 3}
    )
    drain, events = await collect(run["id"])
    assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "done"
    await drain()
    st = await state(admin, gid)
    ips = sorted(e["value"] for e in st["entities"] if e["type_id"] == "rastro.IPv4Address")
    assert ips == ["192.0.2.1", "192.0.2.2", "192.0.2.3"]
    kinds = [e["type"] for e in events]
    assert kinds[0] == "job" and "log" in kinds and "ops" in kinds and kinds[-1] == "done"
    ops = next(e for e in events if e["type"] == "ops")
    assert ops["version"] == st["version"] and ops["ops"][0]["author_kind"] == "transform"
    got = (await admin.get(f"/api/runs/{run['id']}")).json()
    assert got["status"] == "done" and got["jobs"][0]["results"] == 3


async def test_la_segunda_vez_sale_de_la_cache(admin: Client, reg: TransformRegistry) -> None:
    gid2, run = await launch(admin, "demo.x.dns_to_ip", ("rastro.DNSName", "www.ejemplo.com"))
    await run_transform(ctx(reg), run["jobs"][0]["id"])
    ids = [run["jobs"][0]["input_entity_id"]]
    run2 = (await start(admin, gid2, "demo.x.dns_to_ip", ids)).json()  # mismo caso
    await run_transform(ctx(reg), run2["jobs"][0]["id"])
    job = (await admin.get(f"/api/runs/{run2['id']}")).json()["jobs"][0]
    assert job["cached"] is True and job["results"] == 2
    # lo que sale de la caché conserva la huella y la URL de la respuesta original
    st = await state(admin, gid2)
    ip = next(e for e in st["entities"] if e["type_id"] == "rastro.IPv4Address")
    prov = ip["provenance"][0]
    assert len(prov["raw_response_sha256"]) == 64
    assert prov["source_url"] == "https://dns.example/www.ejemplo.com"


async def test_la_cache_no_cruza_casos(admin: Client, reg: TransformRegistry) -> None:
    """F17 y F19: lo que un caso siembra en la caché no sirve a otro ni delata su consulta."""
    _, run_a = await launch(admin, "demo.x.dns_to_ip", ("rastro.DNSName", "WWW.Ejemplo.com"))
    await run_transform(ctx(reg), run_a["jobs"][0]["id"])
    _, run_b = await launch(admin, "demo.x.dns_to_ip", ("rastro.DNSName", "www.ejemplo.com"))
    await run_transform(ctx(reg), run_b["jobs"][0]["id"])
    job = (await admin.get(f"/api/runs/{run_b['id']}")).json()["jobs"][0]
    assert job["cached"] is False and job["results"] == 2


async def test_la_cache_distingue_las_propiedades_de_la_entidad(
    admin: Client, reg: TransformRegistry
) -> None:
    """F5: mismo valor y otras propiedades (LEI, CIK, coordenadas) no es un acierto de caché."""
    gid, run = await launch(admin, "demo.x.dns_to_ip", ("rastro.DNSName", "www.ejemplo.com"))
    await run_transform(ctx(reg), run["jobs"][0]["id"])
    eid = run["jobs"][0]["input_entity_id"]
    async with AsyncSession(get_engine()) as db:
        ent = await db.get(Entity, uuid.UUID(eid))
        assert ent is not None
        ent.properties = {"lei": "549300URJH9VSI58CS32"}
        await db.commit()
    run2 = (await start(admin, gid, "demo.x.dns_to_ip", [eid])).json()
    await run_transform(ctx(reg), run2["jobs"][0]["id"])
    job = (await admin.get(f"/api/runs/{run2['id']}")).json()["jobs"][0]
    assert job["cached"] is False
    run3 = (await start(admin, gid, "demo.x.dns_to_ip", [eid])).json()  # mismas propiedades
    await run_transform(ctx(reg), run3["jobs"][0]["id"])
    assert (await admin.get(f"/api/runs/{run3['id']}")).json()["jobs"][0]["cached"] is True


async def test_el_limite_recorta(admin: Client, reg: TransformRegistry) -> None:
    gid, run = await launch(
        admin, "demo.x.dns_to_ip", ("rastro.DNSName", "a.ejemplo.com"), settings={"n": 20}
    )
    await run_transform(ctx(reg), run["jobs"][0]["id"])
    st = await state(admin, gid)
    assert sum(e["type_id"] == "rastro.IPv4Address" for e in st["entities"]) == 12


async def test_timeout_termina_con_error_sin_romper_el_lote(
    admin: Client, reg: TransformRegistry
) -> None:
    _, run = await launch(
        admin, "demo.x.slow", ("rastro.Domain", "a.com"), ("rastro.Domain", "b.com")
    )
    a, b = (j["id"] for j in run["jobs"])
    assert await run_transform(ctx(reg), a) == "error"
    assert await run_transform(ctx(reg), b) == "error"
    got = (await admin.get(f"/api/runs/{run['id']}")).json()
    assert got["status"] == "done" and got["failed"] == 2
    assert "tiempo agotado" in got["jobs"][0]["error"]


async def test_la_clave_nunca_sale_en_el_error(admin: Client, reg: TransformRegistry) -> None:
    async with AsyncSession(get_engine()) as db:
        from sqlalchemy import select

        from rastro_api.db.models import User

        uid = await db.scalar(select(User.id).where(User.username == "root"))
        assert uid is not None
        await keys.store_key(db, master_key(), source_id="demokey", secret=SECRET, created_by=uid)
        await db.commit()
    _, run = await launch(admin, "demo.x.boom", ("rastro.Domain", "a.com"))
    drain, events = await collect(run["id"])
    assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "error"
    await drain()
    got = (await admin.get(f"/api/runs/{run['id']}")).json()
    assert "RuntimeError" in got["jobs"][0]["error"] and SECRET not in json.dumps(got)
    assert SECRET not in json.dumps(events)
    gid, run = await launch(admin, "demo.x.keyed", ("rastro.Domain", "b.com"))
    await run_transform(ctx(reg), run["jobs"][0]["id"])
    st = await state(admin, gid)
    assert f"clave de {len(SECRET)}" in [e["value"] for e in st["entities"]]
    assert SECRET not in json.dumps(st)


async def test_cancelada_no_se_ejecuta(admin: Client, reg: TransformRegistry) -> None:
    gid, run = await launch(admin, "demo.x.dns_to_ip", ("rastro.DNSName", "www.ejemplo.com"))
    await app.state.redis.set(f"run:{run['id']}:cancel", "1")
    assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "cancelled"
    assert len((await state(admin, gid))["entities"]) == 1


async def test_job_repetido_o_inexistente(admin: Client, reg: TransformRegistry) -> None:
    _, run = await launch(admin, "demo.x.any", ("rastro.Domain", "a.com"))
    jid = run["jobs"][0]["id"]
    assert await run_transform(ctx(reg), jid) == "done"
    assert await run_transform(ctx(reg), jid) == "done"  # no se vuelve a ejecutar
    assert await run_transform(ctx(reg), str(uuid.uuid4())) == "missing"
    await asyncio.sleep(0)


async def test_job_borrado_mientras_corre(admin: Client, reg: TransformRegistry) -> None:
    """Si se borra el grafo (y con él el job) a mitad, el worker termina sin AssertionError."""
    from rastro_worker.execute import finish

    async with AsyncSession(get_engine()) as db:
        out = await finish(db, app.state.redis, uuid.uuid4(), uuid.uuid4(), "done")
    assert out == "missing"


async def test_clave_opcional_se_usa_si_la_hay_y_si_no_tambien_corre(
    admin: Client, reg: TransformRegistry
) -> None:
    gid, run = await launch(admin, "demo.x.optkey", ("rastro.Domain", "sin.com"))
    assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "done"
    assert "opcional sin clave" in [e["value"] for e in (await state(admin, gid))["entities"]]
    async with AsyncSession(get_engine()) as db:
        from sqlalchemy import select

        from rastro_api.db.models import User

        uid = await db.scalar(select(User.id).where(User.username == "root"))
        assert uid is not None
        await keys.store_key(db, master_key(), source_id="demokey", secret=SECRET, created_by=uid)
        await db.commit()
    gid, run = await launch(admin, "demo.x.optkey", ("rastro.Domain", "con.com"))
    assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "done"
    st = await state(admin, gid)
    assert "opcional con clave" in [e["value"] for e in st["entities"]]
    assert SECRET not in json.dumps(st)
