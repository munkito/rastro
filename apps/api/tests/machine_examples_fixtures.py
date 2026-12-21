"""Las cinco machines de ejemplo contra el stub de fuentes (F5 · E9b).

API y worker en proceso: el stub de `scripts/e2e` corre en un servidor HTTP local de puerto
efímero y el contexto del worker lleva `source_stub` apuntando a él, como `RASTRO_SOURCE_STUB`
en el E2E. Los transforms son los reales de `core` (registro de la API) y la caché de resultados
se vacía antes de cada prueba para que todas pidan al stub.
"""

import importlib.util
import sys
import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.secrets import keys
from rastro_api.db.base import get_engine
from rastro_api.main import app
from rastro_api.routers.common import master_key
from tests.conftest import Client
from tests.graph_api_helpers import add, new_graph, post_ok, state
from tests.machine_run_fixtures import drain, get_run, launch
from tests.machine_run_fixtures import wctx as _base_wctx

STUB_PATH = Path(__file__).resolve().parents[3] / "scripts" / "e2e" / "sources_stub.py"
FAKE_KEY = "fake-test-virustotal-key"


def _load_stub() -> Any:
    spec = importlib.util.spec_from_file_location("sources_stub_e9b", STUB_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["sources_stub_e9b"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def stub_url() -> Iterator[str]:
    """URL base del stub en un puerto efímero de 127.0.0.1."""
    stub = _load_stub()
    server = ThreadingHTTPServer(("127.0.0.1", 0), stub.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
async def fresh_cache(started_app: None) -> None:
    async with get_engine().begin() as conn:
        await conn.execute(text("TRUNCATE transform_cache"))


@pytest.fixture
def ctx(stub_url: str) -> dict[str, Any]:
    """`ctx` del worker con las fuentes simuladas; la red del stub (127.0.0.0/8) se permite."""
    base = _base_wctx(app.state.transforms)
    return {**base, "source_stub": stub_url, "allow": ("127.0.0.0/8",)}


async def store_fake_key(source_id: str = "virustotal") -> None:
    """Una clave de prueba cifrada con la clave maestra, como las del administrador."""
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        uid = (await db.execute(text("SELECT id FROM users WHERE username = 'root'"))).scalar_one()
        await db.execute(text("DELETE FROM api_keys WHERE source_id = :s"), {"s": source_id})
        await keys.store_key(db, master_key(), source_id=source_id, secret=FAKE_KEY, created_by=uid)
        await db.commit()


async def graph_with(client: Client, type_id: str, *values: str) -> tuple[str, list[str]]:
    _, gid = await new_graph(client)
    res = await post_ok(client, gid, 0, add(*values, type_id=type_id))
    ids = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    return gid, ids


async def run_machine(
    client: Client, ctx: dict[str, Any], ref: str, gid: str, ids: list[str], **kw: Any
) -> dict[str, Any]:
    """Lanza la machine y vacía la cola hasta que termina o se detiene en una pregunta."""
    r = await launch(client, gid, ref, ids, **{"disclaimers_accepted": True, **kw})
    assert r.status_code == 202, r.text
    run: dict[str, Any] = r.json()
    await drain(ctx, rounds=60)
    return await get_run(client, run["id"])


def by_type(st: dict[str, Any], type_id: str) -> dict[str, dict[str, Any]]:
    """Entidades vivas del tipo, por valor."""
    return {e["value"]: e for e in st["entities"] if e["type_id"] == type_id}


async def entities(client: Client, gid: str, type_id: str) -> dict[str, dict[str, Any]]:
    return by_type(await state(client, gid), type_id)


async def answer(client: Client, run: dict[str, Any], choice: str) -> Any:
    return await client.post(
        f"/api/machine-runs/{run['id']}/answer",
        json={"prompt_id": run["prompt"]["prompt_id"], "answer": choice},
    )
