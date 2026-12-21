"""Programaciones, diff y webhooks en las pruebas (F5 · E6).

- `watch.x.list`: un transform cuya salida se lee de un fichero JSON (lista de IP), para que dos
  ejecuciones programadas den resultados distintos. Lleva la caché de 24 h por defecto.
- `Receiver`: un receptor HTTP real en 127.0.0.1 que guarda cada petición (cabeceras y cuerpo)
  y responde con el estado que se le diga.
- `Clock`: un reloj que avanza a mano.
"""

import asyncio
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

from rastro_api.core.catalog.service import load_catalog_service
from rastro_api.core.transforms.registry import TransformRegistry, load_registry
from rastro_api.main import app
from tests.transform_fixtures import DEMO, ROOT

WATCH = """
import json

from rastro_sdk import transform


@transform(id="watch.x.list", active=False, input="rastro.DNSName",
           outputs=["rastro.IPv4Address"], version="1.0.0")
async def listed(entity, ctx):
    values = json.loads(open(PATH, encoding="utf-8").read())
    return [ctx.entity("rastro.IPv4Address", v) for v in values]
"""

WATCH_MACHINE = """\
display_name: Vigilancia
input: rastro.DNSName
steps:
  - run: watch.x.list
"""

PERSONAL_MACHINE = """\
display_name: Con datos personales
input: rastro.Domain
steps:
  - run: demo.x.personal
"""


def _package(root: Path, pkg: str, code: str) -> None:
    d = root / pkg
    (d / "transforms").mkdir(parents=True)
    (d / "tests").mkdir()
    manifest = {
        "id": pkg, "version": "1.0.0", "contract": 1, "name": pkg, "author": "a",
        "license": "MIT", "enabled_by_default": True, "transforms": ["transforms/x.py"],
    }  # fmt: skip
    (d / "package.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    (d / "transforms" / "x.py").write_text(code, encoding="utf-8")


@dataclass
class Watch:
    reg: TransformRegistry
    path: Path

    def set(self, *values: str) -> None:
        self.path.write_text(json.dumps(list(values)), encoding="utf-8")


@pytest.fixture
def watch(tmp_path: Path) -> Iterator[Watch]:
    plugins = tmp_path / "plugins"
    plugins.mkdir()
    (plugins / "core").symlink_to(ROOT / "core")
    data = tmp_path / "values.json"
    _package(plugins, "watch", WATCH.replace("PATH", repr(str(data))))
    _package(plugins, "demo", DEMO)
    w = Watch(load_registry(load_catalog_service(plugins), plugins), data)
    w.set()
    old = app.state.transforms
    app.state.transforms = w.reg
    yield w
    app.state.transforms = old


@dataclass
class Clock:
    at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __call__(self) -> datetime:
        return self.at

    def advance(self, **kw: float) -> datetime:
        self.at += timedelta(**kw)
        return self.at


@dataclass
class Request:
    head: dict[str, str]
    body: bytes


class Receiver:
    """Receptor HTTP/1.1 mínimo: guarda las peticiones y responde con `status`."""

    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.requests: list[Request] = []
        self.port = 0
        self._server: asyncio.Server | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/hook"

    async def __aenter__(self) -> "Receiver":
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc: object) -> None:
        assert self._server is not None
        self._server.close()
        await self._server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        raw = await reader.readuntil(b"\r\n\r\n")
        lines = raw.decode("latin-1").split("\r\n")[1:]
        head = {k.strip().lower(): v.strip() for k, _, v in (h.partition(":") for h in lines if h)}
        body = await reader.readexactly(int(head.get("content-length", "0")))
        self.requests.append(Request(head, body))
        writer.write(
            f"HTTP/1.1 {self.status} X\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode()
        )
        await writer.drain()
        writer.close()


def schedule_body(ref: str, ids: list[str], **over: Any) -> dict[str, Any]:
    return {"machine_ref": ref, "cron": "0 * * * *", "tz": "Europe/Madrid", "entity_ids": ids,
            **over}  # fmt: skip
