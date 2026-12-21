"""F6 seguridad (lote b): ruta de ejecución del worker. Sustitutos sueltos en resultados y en
mensajes de error (F40, F46: un job nunca se queda en 'running') y alcance de
`RASTRO_EGRESS_ALLOW` (F23)."""

from collections.abc import Iterator
from dataclasses import fields, replace
from pathlib import Path
from typing import Any

import pytest

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.remote import RemoteSpec
from rastro_api.main import app
from rastro_sdk import TransformSpec
from rastro_worker import execute
from rastro_worker.execute import run_transform
from tests.conftest import Client
from tests.graph_api_helpers import state
from tests.test_worker_execute import ctx, launch
from tests.transform_fixtures import demo_registry

PRIVATE = ("10.0.0.0/8",)


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[TransformRegistry]:
    old = app.state.transforms
    app.state.transforms = r = demo_registry(tmp_path)
    yield r
    app.state.transforms = old


def swap(reg: TransformRegistry, tid: str, func: Any) -> None:
    spec = reg.get(tid)
    assert spec is not None
    object.__setattr__(spec, "func", func)


async def test_f6sec_f40_lone_surrogate_in_result_does_not_strand_the_job(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def func(entity: Any, c: Any) -> list[Any]:
        return [c.entity("rastro.Phrase", "titulo \ud800 roto", properties={"nota": "a\udfffb"})]

    swap(reg, "demo.x.any", func)
    gid, run = await launch(admin, "demo.x.any", ("rastro.Unknown", "x"))
    assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "done"
    got = (await admin.get(f"/api/runs/{run['id']}")).json()
    assert got["status"] == "done" and got["jobs"][0]["status"] == "done"
    values = [e["value"] for e in (await state(admin, gid))["entities"]]
    assert "titulo � roto" in values


async def test_f6sec_f46_lone_surrogate_in_error_text_ends_in_error(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def func(entity: Any, c: Any) -> list[Any]:
        raise RuntimeError("el servidor dijo \ud800")

    swap(reg, "demo.x.any", func)
    _, run = await launch(admin, "demo.x.any", ("rastro.Unknown", "x"))
    assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "error"
    got = (await admin.get(f"/api/runs/{run['id']}")).json()
    assert got["jobs"][0]["status"] == "error" and got["status"] == "done"
    assert "RuntimeError" in got["jobs"][0]["error"]


async def test_f6sec_f40_unexpected_failure_never_leaves_running(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(*a: Any, **k: Any) -> Any:
        raise ValueError("fallo inesperado del worker")

    monkeypatch.setattr(execute, "_apply_current", boom)
    _, run = await launch(admin, "demo.x.dns_to_ip", ("rastro.DNSName", "www.ejemplo.com"))
    assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "error"
    got = (await admin.get(f"/api/runs/{run['id']}")).json()
    assert got["jobs"][0]["status"] == "error" and got["status"] == "done"


def _remote(base: TransformSpec) -> RemoteSpec:
    kw = {f.name: getattr(base, f.name) for f in fields(TransformSpec)}
    return RemoteSpec(**kw, server="s", remote_id="r")


async def test_f6sec_f23_egress_allow_only_for_remote_or_declared(
    reg: TransformRegistry,
) -> None:
    local = reg.get("demo.x.dns_to_ip")
    core = reg.get("core.web.page")
    assert local is not None and core is not None
    state_ = {"allow": PRIVATE}
    assert execute.egress_allow_for(local, state_) == ()
    assert execute.egress_allow_for(core, state_) == ()  # URL del usuario: sin lista
    assert execute.egress_allow_for(_remote(local), state_) == PRIVATE
    declared = replace(local, needs_egress=True)
    assert execute.egress_allow_for(declared, state_) == PRIVATE


async def test_f6sec_f23_client_is_built_without_allow_for_local_transforms(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Any] = []
    real = execute.SafeClient

    def spy(**kw: Any) -> Any:
        seen.append(kw["allow"])
        return real(**kw)

    monkeypatch.setattr(execute, "SafeClient", spy)
    _, run = await launch(admin, "demo.x.dns_to_ip", ("rastro.DNSName", "www.ejemplo.com"))
    st = {**ctx(reg), "allow": PRIVATE}
    assert await run_transform(st, run["jobs"][0]["id"]) == "done"
    assert seen == [()]


async def _set_root(**values: Any) -> None:
    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import AsyncSession

    from rastro_api.db.base import get_engine
    from rastro_api.db.models import User

    async with AsyncSession(get_engine()) as db:
        await db.execute(update(User).where(User.username == "root").values(**values))
        await db.commit()


async def test_f6sec_lead_job_de_usuario_desactivado_no_se_ejecuta(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pista sin seguimiento del escaneo F6 (execute.py:230): al empezar el job se vuelve a
    comprobar el acceso; un usuario desactivado mientras el job esperaba no gasta red ni escribe."""
    called: list[Any] = []

    async def func(entity: Any, c: Any) -> list[Any]:
        called.append(entity)
        return []

    swap(reg, "demo.x.any", func)
    _, run = await launch(admin, "demo.x.any", ("rastro.Unknown", "x"))
    await _set_root(disabled=True)
    try:
        assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "error"
    finally:
        await _set_root(disabled=False)
    assert called == []
    got = (await admin.get(f"/api/runs/{run['id']}")).json()
    assert "acceso" in got["jobs"][0]["error"]


async def test_f6sec_lead_job_sin_permiso_de_escritura_no_se_ejecuta(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[Any] = []

    async def func(entity: Any, c: Any) -> list[Any]:
        called.append(entity)
        return []

    swap(reg, "demo.x.any", func)
    _, run = await launch(admin, "demo.x.any", ("rastro.Unknown", "x"))
    await _set_root(role="viewer")  # rol global de solo lectura
    try:
        assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "error"
    finally:
        await _set_root(role="admin")
    assert called == []


async def test_f6sec_f23_con_fuentes_simuladas_el_stub_es_alcanzable(
    reg: TransformRegistry,
) -> None:
    """Con RASTRO_SOURCE_STUB (solo E2E) toda petición de un transform local va al stub, así que
    la lista de redes internas solo le deja llegar a él; sin ella el E2E no alcanza el stub."""
    local = reg.get("demo.x.dns_to_ip")
    assert local is not None
    stub = {"allow": ("10.213.0.0/29",), "source_stub": "http://10.213.0.2:8080"}
    assert execute.egress_allow_for(local, stub) == ("10.213.0.0/29",)
    assert execute.egress_allow_for(local, {"allow": ("10.213.0.0/29",)}) == ()
