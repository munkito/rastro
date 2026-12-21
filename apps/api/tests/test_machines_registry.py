"""Registro de machines (F5 · E3): disco, paquetes instalados con su generación y BD; congelar y
descongelar la definición."""

import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines.registry import (
    MachineRegistry,
    custom_ref,
    load_disk_machines,
    parse_custom_ref,
)
from rastro_api.core.machines.validation import freeze, run_steps, thaw
from rastro_api.core.packages.runtime import CatalogRuntime
from rastro_api.core.packages.stored import StoredPackage
from rastro_api.db.base import get_engine
from rastro_api.db.machine_models import Machine
from rastro_api.db.models import User
from rastro_api.main import app
from tests.conftest import Client
from tests.machine_fixtures import CUSTOM_YAML, PACKAGE_YAML, demo_plugins

OTHER = PACKAGE_YAML.replace("demo.footprint", "acme.otra").replace("Huella demo", "Otra")


def fake_runtime(generation: int | None, packages: list[StoredPackage]) -> CatalogRuntime:
    return cast(CatalogRuntime, SimpleNamespace(generation=generation, installed=packages))


def test_disk_machines_skip_what_does_not_load(tmp_path: Path) -> None:
    plugins, _ = demo_plugins(tmp_path)
    folder = plugins / "demo" / "machines"
    (folder / "rota.yaml").write_text("steps: 1\n", encoding="utf-8")
    (folder / "repetida.yaml").write_text(PACKAGE_YAML, encoding="utf-8")
    (folder / "notas.txt").write_text("no es una machine", encoding="utf-8")
    (folder / "Mayus.yaml").write_text(PACKAGE_YAML, encoding="utf-8")
    entries = load_disk_machines(plugins)
    assert list(entries) == ["demo.footprint"]
    entry = entries["demo.footprint"]
    assert entry.package == "demo" and not entry.custom and entry.yaml == PACKAGE_YAML


def test_installed_machines_reload_with_the_generation(tmp_path: Path) -> None:
    plugins, _ = demo_plugins(tmp_path)
    pkg = StoredPackage("acme", {"machines/otra.yaml": OTHER.encode(), "package.yaml": b"x"})
    runtime = fake_runtime(1, [pkg])
    reg = MachineRegistry(plugins_dir=plugins, runtime=runtime)
    assert set(reg.packaged()) == {"demo.footprint", "acme.otra"}
    runtime.installed = []  # cambia sin cambiar la generación: no se relee
    assert "acme.otra" in reg.packaged()
    runtime.generation = 2
    assert set(reg.packaged()) == {"demo.footprint"}


def test_installed_package_named_custom_is_ignored(tmp_path: Path) -> None:
    plugins, _ = demo_plugins(tmp_path)
    text = OTHER.replace("acme.otra", "custom.otra")
    pkg = StoredPackage("custom", {"machines/otra.yaml": text.encode()})
    reg = MachineRegistry(plugins_dir=plugins, runtime=fake_runtime(1, [pkg]))
    assert set(reg.packaged()) == {"demo.footprint"}


def test_custom_refs() -> None:
    mid = uuid.uuid4()
    assert parse_custom_ref(custom_ref(mid)) == mid
    for bad in ("custom.", "custom.x", "demo.footprint", f"custom{mid}", f"CUSTOM.{mid}"):
        assert parse_custom_ref(bad) is None


async def _store(yaml_text: str, definition: dict[str, Any]) -> uuid.UUID:
    async with AsyncSession(get_engine()) as db:
        user = await db.scalar(select(User).where(User.username == "root"))
        assert user is not None
        row = Machine(name="x", yaml=yaml_text, definition=definition, created_by=user.id)
        db.add(row)
        await db.flush()
        machine_id = row.id
        await db.commit()
        return machine_id


async def test_get_and_page_custom_machines(admin: Client, tmp_path: Path) -> None:
    plugins, _ = demo_plugins(tmp_path)
    reg = MachineRegistry(plugins_dir=plugins, runtime=fake_runtime(None, []))
    mid = await _store(CUSTOM_YAML, {})
    async with AsyncSession(get_engine()) as db:
        entry = await reg.get(db, custom_ref(mid))
        assert entry is not None and entry.custom and entry.defn is not None
        assert entry.display_name == "Mi machine"
        assert await reg.get(db, custom_ref(uuid.uuid4())) is None
        assert await reg.get(db, "demo.nope") is None
        page = await reg.page(db, limit=10, offset=0)
        assert [e.ref for e in page] == ["demo.footprint", custom_ref(mid)]
        assert [e.ref for e in await reg.page(db, limit=1, offset=1)] == [custom_ref(mid)]
        assert await reg.page(db, limit=5, offset=2) == []


async def test_custom_machine_that_no_longer_loads_is_unavailable(
    admin: Client, tmp_path: Path
) -> None:
    mid = await _store("display_name: vieja\nsteps: 3\n", {})
    old = app.state.machines
    plugins, _ = demo_plugins(tmp_path)
    app.state.machines = MachineRegistry(plugins_dir=plugins, runtime=fake_runtime(None, []))
    try:
        r = await admin.get(f"/api/machines/{custom_ref(mid)}")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is False and body["problems"]
        assert body["display_name"] == "x" and body["steps"] == 0
    finally:
        app.state.machines = old


def test_freeze_and_thaw(tmp_path: Path) -> None:
    plugins, _ = demo_plugins(tmp_path)
    entry = load_disk_machines(plugins)["demo.footprint"]
    assert entry.defn is not None
    frozen, sha = freeze(entry.defn, "demo.footprint")
    again, sha2 = freeze(entry.defn, "demo.footprint")
    assert frozen == again and sha == sha2 and len(sha) == 64
    assert frozen["id"] == "demo.footprint"
    other, sha3 = freeze(entry.defn, "custom.otra")
    assert other["id"] == "custom.otra" and sha3 != sha
    back = thaw(frozen)
    assert back.steps == entry.defn.steps and back.inputs == entry.defn.inputs
    assert [p for p, _ in run_steps(back)] == ["steps/0"]
