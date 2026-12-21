"""Triggers en las pruebas (F5 · E5): el paquete `demo` con tres transforms más para bucles
(nombre DNS → frase → nombre DNS y nombre DNS → nombre DNS), machines con triggers y ayudas
para activarlos, barrer y leer lo que lanzaron."""

import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import load_catalog_service
from rastro_api.core.transforms.registry import TransformRegistry, load_registry
from rastro_api.db.base import get_engine
from rastro_api.db.machine_models import GraphTrigger
from rastro_api.db.notification_models import Notification
from rastro_api.db.transform_models import TransformRun
from rastro_api.main import app
from tests.conftest import Client
from tests.machine_run_fixtures import create_machine
from tests.transform_fixtures import DEMO, ROOT

EXTRA = """

import hashlib


@transform(id="demo.t.dns_to_phrase", active=False, input="rastro.DNSName",
           outputs=["rastro.Phrase"], version="1.0.0")
async def dns_to_phrase(entity, ctx):
    return [ctx.entity("rastro.Phrase", "frase " + entity.value)]


@transform(id="demo.t.phrase_to_dns", active=False, input="rastro.Phrase",
           outputs=["rastro.DNSName"], version="1.0.0")
async def phrase_to_dns(entity, ctx):
    digest = hashlib.sha1(entity.value.encode()).hexdigest()[:12]
    return [ctx.entity("rastro.DNSName", digest + ".bucle.example")]


@transform(id="demo.t.dns_sub", active=False, input="rastro.DNSName",
           outputs=["rastro.DNSName"], version="1.0.0")
async def dns_sub(entity, ctx):
    return [ctx.entity("rastro.DNSName", "x." + entity.value)]
"""

DNS = "entity.type == 'rastro.DNSName'"
PHRASE = "entity.type == 'rastro.Phrase'"


def trigger_yaml(name: str, when: str, run: str, input_type: str = "rastro.DNSName") -> str:
    return (
        f"display_name: {name}\ninput: {input_type}\nsteps:\n  - run: {run}\n"
        f'triggers:\n  - when: "{when}"\n    run: {run}\n'
    )


def trigger_registry(tmp_path: Path) -> TransformRegistry:
    plugins = tmp_path / "plugins"
    plugins.mkdir()
    (plugins / "core").symlink_to(ROOT / "core")
    demo = plugins / "demo"
    (demo / "transforms").mkdir(parents=True)
    (demo / "tests").mkdir()
    manifest = {
        "id": "demo", "version": "1.0.0", "contract": 1, "name": "Demo", "author": "a",
        "license": "MIT", "enabled_by_default": True, "transforms": ["transforms/x.py"],
    }  # fmt: skip
    (demo / "package.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    (demo / "transforms" / "x.py").write_text(DEMO + EXTRA, encoding="utf-8")
    return load_registry(load_catalog_service(plugins), plugins)


@pytest.fixture
def treg(tmp_path: Path) -> Iterator[TransformRegistry]:
    old = app.state.transforms
    app.state.transforms = r = trigger_registry(tmp_path)
    yield r
    app.state.transforms = old


RESET = text(
    "INSERT INTO machine_settings (id, triggers_enabled, triggers_per_graph_hour,"
    " schedules_enabled, updated_by) VALUES (1, true, NULL, true, NULL)"
    " ON CONFLICT (id) DO UPDATE SET triggers_enabled = true, triggers_per_graph_hour = NULL,"
    " schedules_enabled = true, updated_by = NULL"
)


@pytest.fixture(autouse=True)
async def reset_settings() -> AsyncIterator[None]:
    """`clean` no toca `machine_settings` (no tiene FK a los usuarios): su fila única vuelve a
    los valores por defecto (todo encendido) antes y después de cada prueba."""
    async with get_engine().begin() as conn:
        await conn.execute(RESET)
    yield
    async with get_engine().begin() as conn:
        await conn.execute(RESET)


async def enable(client: Client, gid: str, ref: str, **kw: Any) -> Any:
    return await client.put(
        f"/api/graphs/{gid}/triggers/{ref}", json={"enabled": True, "confirm": False, **kw}
    )


async def enabled_machine(client: Client, gid: str, yaml_text: str) -> str:
    ref = await create_machine(client, yaml_text)
    r = await enable(client, gid, ref)
    assert r.status_code == 200, r.text
    return ref


async def trigger_runs(gid: str) -> list[TransformRun]:
    async with AsyncSession(get_engine()) as db:
        rows = await db.scalars(
            select(TransformRun)
            .where(TransformRun.graph_id == uuid.UUID(gid), TransformRun.trigger_ref.is_not(None))
            .order_by(TransformRun.created_at)
        )
        return list(rows.all())


async def trigger_row(gid: str, ref: str) -> GraphTrigger:
    async with AsyncSession(get_engine()) as db:
        row = await db.get(GraphTrigger, (uuid.UUID(gid), ref))
        assert row is not None
        return row


async def notifications(kind: str) -> list[Notification]:
    async with AsyncSession(get_engine()) as db:
        rows = await db.scalars(select(Notification).where(Notification.kind == kind))
        return list(rows.all())


async def backdate_ops(gid: str, hours: float) -> None:
    """Las operaciones del grafo, `hours` horas atrás (`graph_ops` es append-only: solo en las
    pruebas se desactivan sus triggers, como en `clean`)."""
    async with get_engine().begin() as conn:
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        await conn.execute(
            text(
                "UPDATE graph_ops SET created_at = created_at - make_interval(secs => :s)"
                " WHERE graph_id = :g"
            ),
            {"s": hours * 3600, "g": gid},
        )
