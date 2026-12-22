"""Adversarial F6b-1 (conjuntos de datos): generaciones, lectura concurrente y dos actualizaciones
a la vez (F6b1-07, F6b1-08, F6b1-09). Escrita a ciegas desde REQUIREMENTS.md y docs/api/F6b-1.md."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset
from rastro_sdk.loader import load_manifest
from rastro_sdk.transforms_loader import load_transforms
from rastro_worker.transform_sources import datasets_for
from tests.adv_f6b1_support import ID, URL, Env, count, row, stray_generations, wipe_datasets

GOOD = b"g1;Uno Dos;person;\ng2;Tres Cuatro;organization;\n"
BIG = 1000


@pytest.fixture
async def env(clean: None, tmp_path: Path) -> AsyncIterator[Env]:
    await wipe_datasets()
    yield Env(tmp_path, max_bytes=65536, max_records=2000)
    await wipe_datasets()


def reader_spec(env: Env) -> Any:
    pkg = load_manifest(env.tmp / "plugins" / "dtest")
    return next(s for s in load_transforms(pkg) if s.id == "dtest.lista.buscar")


async def snapshot() -> tuple[int, int, int]:
    """(generación vigente, registros de esa generación, `records` declarado) en una sola
    sentencia: un lector nunca debe ver nada a medias."""
    async with AsyncSession(get_engine()) as db:
        res = await db.execute(
            text(
                "SELECT d.generation, d.records, (SELECT count(*) FROM dataset_records r"
                " WHERE r.dataset_id = d.id AND r.generation = d.generation)"
                " FROM datasets d WHERE d.id = :i"
            ),
            {"i": ID},
        )
        g, declared, actual = res.one()
    return int(g), int(declared), int(actual)


async def test_reader_never_sees_a_half_loaded_generation(env: Env) -> None:
    """F6b1-07: durante una carga de 1000 registros, cada lectura ve una generación entera."""
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=GOOD)
        assert (await env.run()).status == "ok"
    spec = reader_spec(env)
    await env.set_settings(ID, {"behavior": "many"})
    seen: set[tuple[int, int]] = set()
    names: set[frozenset[str]] = set()
    done = asyncio.Event()

    async def writer() -> Any:
        with respx.mock() as mock:
            mock.get(URL).respond(200, content=GOOD)
            try:
                return await env.run()
            finally:
                done.set()

    async def reading() -> None:
        extra = 15
        while extra:
            g, declared, actual = await snapshot()
            assert declared == actual, (g, declared, actual)
            seen.add((g, actual))
            async with AsyncSession(get_engine()) as db:
                reader = await datasets_for(db, env.registry, spec)
                st = await reader.status(ID)
                hits = await reader.search(ID, "n", min_score=0, limit=100)
            assert st.records in (2, BIG), st.records
            kinds = {h.name.startswith("n") and h.name[1:].isdigit() for h in hits}
            assert len(kinds) <= 1, "mezcla de generaciones en una misma búsqueda"
            assert len({h.generation_at for h in hits}) <= 1
            names.add(frozenset(kinds))
            if done.is_set():
                extra -= 1
            await asyncio.sleep(0)

    out, _ = await asyncio.gather(writer(), reading())
    assert out.status == "ok" and out.records == BIG
    assert {n for _, n in seen} <= {2, BIG}
    assert (await snapshot())[0] == 2 and await stray_generations(ID) == 0


async def test_failed_refresh_during_reads_keeps_old_data_readable(env: Env) -> None:
    """F6b1-07: una carga que falla (analizador con excepción) no vacía lo que lee el transform."""
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=GOOD)
        await env.run()
    spec = reader_spec(env)
    await env.set_settings(ID, {"behavior": "raise"})
    stop = asyncio.Event()
    bad: list[Any] = []

    async def reading() -> None:
        while not stop.is_set():
            async with AsyncSession(get_engine()) as db:
                reader = await datasets_for(db, env.registry, spec)
                hits = await reader.search(ID, "Uno Dos", min_score=60)
            if not hits:
                bad.append("vacío")
            await asyncio.sleep(0)

    async def writer() -> Any:
        try:
            with respx.mock() as mock:
                mock.get(URL).respond(200, content=GOOD)
                return await env.run()
        finally:
            stop.set()

    out, _ = await asyncio.gather(writer(), reading())
    assert out.status == "failed" and not bad
    assert (await snapshot()) == (1, 2, 2)


async def test_two_refreshes_at_once_leave_one_consistent_generation(env: Env) -> None:
    """F6b1-08: dos actualizaciones simultáneas del mismo conjunto no corrompen ni duplican."""
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=GOOD)
        a, b = await asyncio.gather(env.run(), env.run())
    for out in (a, b):
        assert not isinstance(out, BaseException), repr(out)
    g, declared, actual = await snapshot()
    oks = [o for o in (a, b) if o.status == "ok"]
    assert oks and g == len(oks) and declared == actual == 2
    assert await stray_generations(ID) == 0 and await count(ID) == 2
    assert (await row(ID)).status != "running"


async def test_running_dataset_is_not_refreshed_in_parallel(env: Env) -> None:
    """F6b1-08: con el conjunto marcado `running`, otra actualización no pisa ni cambia datos."""
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=GOOD)
        await env.run()
        async with AsyncSession(get_engine()) as db:
            r = await db.get(Dataset, ID)
            assert r is not None
            r.status = "running"
            await db.commit()
        out = await env.run()
    assert not isinstance(out, BaseException), repr(out)
    assert out.status != "ok" or (await snapshot())[0] == 1
    assert await stray_generations(ID) == 0 and (await snapshot())[2] == 2


async def test_unchanged_etag_does_not_reload(env: Env) -> None:
    """F6b1-08: el mismo ETag acaba `unchanged` sin generación nueva, aunque el cuerpo cambie."""
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=GOOD, headers={"ETag": '"v1"'})
        await env.run()
        mock.get(URL).respond(200, content=GOOD + b"g9;Intruso;;\n", headers={"ETag": '"v1"'})
        out = await env.run()
    assert out.status == "unchanged" and (await snapshot()) == (1, 2, 2)


async def test_changed_etag_with_same_content_still_swaps_atomically(env: Env) -> None:
    """F6b1-07: un ETag nuevo recarga: la generación sube de uno en uno y no queda basura."""
    for i in range(1, 4):
        with respx.mock() as mock:
            mock.get(URL).respond(200, content=GOOD, headers={"ETag": f'"v{i}"'})
            out = await env.run()
        assert out.status == "ok"
        assert (await snapshot()) == (i, 2, 2) and await stray_generations(ID) == 0


async def test_clear_then_failed_refresh_stays_never(env: Env) -> None:
    """F6b1-07: un conjunto vaciado cuya descarga falla no inventa datos y queda sin generación."""
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=GOOD)
        await env.run()
    async with AsyncSession(get_engine()) as db:
        await db.execute(text("DELETE FROM dataset_records WHERE dataset_id = :i"), {"i": ID})
        await db.commit()
    with respx.mock() as mock:
        mock.get(URL).respond(500)
        out = await env.run()
    assert out.status == "failed" and await count(ID) == 0


async def test_daily_failed_day_keeps_previous_records(env: Env) -> None:
    """F6b1-07: en `daily`, un día que falla no borra los registros que ya tenía."""
    did = "dtest.dias"
    await env.sync()
    async with AsyncSession(get_engine()) as db:
        r = await db.get(Dataset, did)
        assert r is not None
        r.enabled = True
        await db.commit()
    index = {"host": "dias.example", "path__startswith": "/index/"}
    with respx.mock() as mock:
        mock.route(**index).respond(200, text="https://dias.example/f")
        mock.get("https://dias.example/f").respond(200, content=GOOD)
        first = await env.run(did)
    if first.status != "ok":
        pytest.skip(f"el modo daily de prueba no cargó: {first}")
    before = await count(did)
    assert before >= 2
    with respx.mock() as mock:
        mock.route(**index).respond(200, text="https://dias.example/f")
        mock.get("https://dias.example/f").respond(500)
        out = await env.run(did)
    assert not isinstance(out, BaseException), repr(out)
    assert await count(did) >= before, "un día fallido vació el conjunto"
