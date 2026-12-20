"""Soporte de las pruebas adversariales de remotos (F6 · E3): servidor falso con respx y helpers."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx
import respx

from rastro_api.main import app
from rastro_api.routers.common import master_key
from rastro_worker.execute import run_transform
from tests.conftest import Client
from tests.test_transforms_runs_api import graph_with, start

URL = "https://remoto.example"
TOKEN = "ADVTOKEN-e3-0123456789abcdef-ZZZ"
MIB = 1024 * 1024


def tdef(tid: str = "saludo", **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": tid,
        "display_name": "Saludo",
        "description": "Prueba",
        "input": ["rastro.Domain"],
        "outputs": ["rastro.Phrase"],
        "version": "1.0.0",
        "active": False,
        "personal_data": False,
        "settings": {},
        "timeout": 30,
    }
    base.update(over)
    return base


def manifest(*transforms: dict[str, Any], **over: Any) -> dict[str, Any]:
    m: dict[str, Any] = {
        "protocol": "rastro-remote/1",
        "server": {"name": "adv", "version": "1.0.0"},
        "transforms": list(transforms) or [tdef()],
    }
    m.update(over)
    return m


@contextmanager
def remote(
    mf: Any = None, status: int = 200, raw: bytes | None = None
) -> Iterator[respx.MockRouter]:
    """Servidor remoto falso: `GET /manifest` devuelve `mf`."""
    with respx.mock(assert_all_called=False) as mock:
        content = (
            raw if raw is not None else json.dumps(mf if mf is not None else manifest()).encode()
        )
        mock.get(f"{URL}/manifest").mock(
            return_value=httpx.Response(
                status, content=content, headers={"content-type": "application/json"}
            )
        )
        yield mock


async def add_server(admin: Client, name: str = "adv", **over: Any) -> httpx.Response:
    body: dict[str, Any] = {"name": name, "kind": "rastro", "url": URL, "token": TOKEN}
    body.update(over)
    return await admin.post("/api/admin/remote-servers", json=body)


async def new_server(admin: Client, name: str = "adv", **over: Any) -> str:
    r = await add_server(admin, name, **over)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def read_manifest(admin: Client, sid: str, mf: Any = None, **kw: Any) -> httpx.Response:
    with remote(mf, **kw):
        return await admin.post(f"/api/admin/remote-servers/{sid}/manifest")


async def ready(admin: Client, mf: Any = None, name: str = "adv", **over: Any) -> str:
    """Alta + lectura del manifiesto aceptada; devuelve el id del servidor."""
    sid = await new_server(admin, name, **over)
    r = await read_manifest(admin, sid, mf)
    assert r.status_code == 200, r.text
    return sid


async def enable(admin: Client, tid: str) -> None:
    r = await admin.put(f"/api/admin/transforms/{tid}", json={"enabled": True})
    assert r.status_code == 200, r.text


def worker_ctx(allow: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "redis": app.state.redis,
        "registry": app.state.transforms,
        "catalog": app.state.catalog,
        "master": master_key(),
        "allow": allow,
    }


async def launch_run(
    admin: Client, tid: str, value: str = "example.com", **kw: Any
) -> tuple[str, str, httpx.Response]:
    """Lanza el transform sobre un dominio; devuelve (id del grafo, id del job o '', respuesta)."""
    _, gid, ids = await graph_with(admin, ("rastro.Domain", value))
    r = await start(admin, gid, tid, ids, **kw)
    job = r.json()["jobs"][0]["id"] if r.status_code == 202 else ""
    return gid, job, r


async def run_job(job_id: str, allow: tuple[str, ...] = ()) -> Any:
    return await run_transform(worker_ctx(allow), job_id)


def run_route(mock: respx.MockRouter, tid: str = "saludo") -> respx.Route:
    return mock.post(f"{URL}/run/{tid}")
