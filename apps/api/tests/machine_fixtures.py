"""Machines de prueba (F5 · E3): el paquete `demo` de `transform_fixtures` con una machine en
`machines/`, montado como registro de transforms y de machines de la app."""

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest

from rastro_api.core.machines.registry import MachineRegistry
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.main import app
from tests.conftest import Client, MakeClient
from tests.transform_fixtures import demo_registry

PACKAGE_YAML = """\
id: demo.footprint
display_name: Huella demo
description: De nombre a IP pública.
input: rastro.DNSName
steps:
  - run: demo.x.dns_to_ip
  - filter: {where: "entity.ip_scope == 'public'"}
  - bookmark: red
"""

CUSTOM_YAML = """\
# una machine propia
display_name: Mi machine
input: rastro.DNSName
steps:
  - run: demo.x.dns_to_ip
    limit: 50
  - bookmark: blue
"""

# pide confirmación (datos personales y clave) y tiene disclaimer
SENSITIVE_YAML = """\
display_name: Sensible
input: rastro.Domain
steps:
  - parallel:
      - run: demo.x.personal
      - run: demo.x.keyed
  - run: demo.x.optkey
  - run: demo.x.disclaimer
"""


def custom_yaml(name: str = "Mi machine", run: str = "demo.x.dns_to_ip") -> str:
    return CUSTOM_YAML.replace("Mi machine", name).replace("demo.x.dns_to_ip", run)


def demo_plugins(tmp_path: Path) -> tuple[Path, TransformRegistry]:
    """Carpeta de plugins con `core` y `demo` (con su machine) y el registro de transforms."""
    transforms = demo_registry(tmp_path)
    _core_without_machines(tmp_path / "plugins" / "core")
    machines = tmp_path / "plugins" / "demo" / "machines"
    machines.mkdir()
    (machines / "footprint.yaml").write_text(PACKAGE_YAML, encoding="utf-8")
    return tmp_path / "plugins", transforms


@pytest.fixture
def demo_machines(tmp_path: Path) -> Iterator[MachineRegistry]:
    """La app con los transforms y las machines de `demo` mientras dura la prueba."""
    plugins, transforms = demo_plugins(tmp_path)
    old = app.state.transforms, app.state.machines
    app.state.transforms = transforms
    app.state.machines = reg = MachineRegistry(plugins_dir=plugins, runtime=app.state.catalog_rt)
    yield reg
    app.state.transforms, app.state.machines = old


@pytest.fixture
async def analyst_client(make_user: MakeClient) -> AsyncIterator[Client]:
    """La analista «ana»."""
    client = await make_user("ana")
    yield client
    await client.aclose()


def _core_without_machines(core: Path) -> None:
    """`core` llega como enlace al paquete real: se cambia por una carpeta que enlaza todo salvo
    `machines/` (las de ejemplo se prueban en plugins/core/tests/test_machines.py). Nunca se
    borra nada a través del enlace."""
    real = core.resolve()
    core.unlink()
    core.mkdir()
    for child in real.iterdir():
        if child.name != "machines":
            (core / child.name).symlink_to(child)
