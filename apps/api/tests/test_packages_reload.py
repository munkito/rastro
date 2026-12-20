"""Recarga del catálogo sin reiniciar: otra instancia, el worker y la carrera con un job en
marcha (F6 · E5)."""

import dataclasses
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rastro_api.core.catalog import generation
from rastro_api.core.catalog.service import load_catalog_service
from rastro_api.core.packages.runtime import CatalogRuntime, refresh_ctx
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.main import app
from rastro_api.routers.common import master_key
from rastro_api.settings import get_settings
from rastro_sdk import OutEntity
from rastro_worker.execute import run_transform
from tests.conftest import Client
from tests.graph_api_helpers import state
from tests.package_fixtures import install_ok
from tests.test_transforms_runs_api import graph_with, start
from tests.transform_fixtures import demo_registry


def other_instance(check_seconds: float = 0.0) -> CatalogRuntime:
    """Otra API u otro worker: su propio catálogo del núcleo y su propio runtime."""
    rt: CatalogRuntime = app.state.catalog_rt
    plugins = get_settings().plugins_dir
    return CatalogRuntime(
        load_catalog_service(plugins),
        rt.base_registry,
        plugins_dir=plugins,
        check_seconds=check_seconds,
    )


async def test_otra_instancia_ve_instalar_y_desinstalar(admin: Client) -> None:
    other = other_instance()
    await other.refresh(force=True)
    assert "acme.Widget" not in other.catalog
    await install_ok(admin)
    assert await other.refresh() is True
    assert "acme.Widget" in other.catalog
    assert other.catalog.icon_svg("acme.Widget") is not None
    assert other.registry._catalog is other.catalog
    assert await other.refresh() is False  # misma generación: no recarga
    assert (await admin.delete("/api/admin/packages/acme")).status_code == 200
    assert await other.refresh() is True
    assert "acme.Widget" not in other.catalog


async def test_comprueba_como_mucho_cada_tantos_segundos(admin: Client) -> None:
    other = other_instance(check_seconds=3600)
    await other.refresh(force=True)
    await install_ok(admin)
    assert await other.refresh() is False  # aún no toca mirar
    assert await other.refresh(force=True) is True


async def test_la_api_recarga_en_la_siguiente_peticion(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    rt: CatalogRuntime = app.state.catalog_rt
    old_catalog, old_registry, old_gen = rt.catalog, rt.registry, rt.generation
    await install_ok(admin)
    # esta instancia como si otra hubiera instalado: vuelve al catálogo viejo
    rt.catalog, rt.registry, rt.generation = old_catalog, old_registry, old_gen
    app.state.catalog, app.state.transforms = old_catalog, old_registry
    monkeypatch.setattr(rt, "check_seconds", 0.0)
    r = await admin.get("/api/catalog/entity-types")
    assert "acme.Widget" in {t["id"] for t in r.json()["types"]}
    assert app.state.catalog is rt.catalog and rt.generation != old_gen


async def test_el_worker_recarga_su_ctx(admin: Client) -> None:
    other = other_instance()
    await other.refresh(force=True)
    ctx: dict[str, Any] = {
        "catalog_rt": other,
        "catalog": other.catalog,
        "registry": other.registry,
    }
    await install_ok(admin)
    assert await refresh_ctx(ctx) is True
    assert "acme.Widget" in ctx["catalog"] and ctx["registry"]._catalog is ctx["catalog"]


async def test_lote_con_catalogo_viejo_no_entra(admin: Client) -> None:
    """Un lote validado con un catálogo de otra generación no se escribe (`CatalogChanged`)."""
    from sqlalchemy.ext.asyncio import AsyncSession

    rt: CatalogRuntime = app.state.catalog_rt
    async with AsyncSession(get_engine()) as db:
        await generation.check(db, rt.catalog)  # la suya: pasa
        stale = rt.catalog
        stale_gen = rt.catalog.generation
        assert stale_gen is not None
        rt.catalog.generation = stale_gen - 1
        try:
            with pytest.raises(generation.CatalogChanged):
                await generation.check(db, stale)
        finally:
            rt.catalog.generation = stale_gen


# --- carrera con un job en marcha -----------------------------------------------------------


@pytest.fixture
def racing(tmp_path: Path, admin: Client) -> Iterator[dict[str, Any]]:
    """Un transform cuyo `func` desinstala el paquete mientras corre (como otro admin a la vez)
    y devuelve un `acme.Widget` y una frase."""
    base = demo_registry(tmp_path)
    proto = base.get("demo.x.any")
    assert proto is not None
    seen: dict[str, Any] = {}

    async def func(entity: Any, ctx: Any) -> list[OutEntity]:
        r = await admin.delete("/api/admin/packages/acme")
        seen["uninstall"] = r.status_code
        return [
            ctx.entity("acme.Widget", "W-RACE"),
            ctx.entity("rastro.Phrase", "frase que sí entra"),
        ]

    spec = dataclasses.replace(
        proto, id="demo.x.race", outputs=("acme.Widget", "rastro.Phrase"), func=func
    )
    old = app.state.transforms
    reg = TransformRegistry(app.state.catalog, [("demo", True, [spec])])
    seen["registry"] = reg
    yield seen
    app.state.transforms = old


async def test_job_empezado_con_el_catalogo_viejo_termina_coherente(
    admin: Client, racing: dict[str, Any]
) -> None:
    await install_ok(admin)
    reg: TransformRegistry = racing["registry"].with_catalog(app.state.catalog)
    app.state.transforms = reg
    worker = other_instance()
    worker.base_registry = reg
    await worker.refresh(force=True)
    assert "acme.Widget" in worker.catalog
    ctx = {
        "redis": app.state.redis,
        "catalog_rt": worker,
        "catalog": worker.catalog,
        "registry": worker.registry,
        "master": master_key(),
        "allow": (),
    }
    _, gid, ids = await graph_with(admin, ("rastro.Domain", "carrera.example"))
    r = await start(admin, gid, "demo.x.race", ids)
    assert r.status_code == 202, r.text
    job_id = r.json()["jobs"][0]["id"]
    status = await run_transform(ctx, job_id)
    assert racing["uninstall"] == 200  # se desinstaló con el job en marcha
    assert status == "done"
    types = {e["type_id"] for e in (await state(admin, gid))["entities"]}
    assert "acme.Widget" not in types  # el tipo ya no existe: no entra
    assert "rastro.Phrase" in types  # lo demás sí
    assert "acme.Widget" not in ctx["catalog"]  # el worker recargó


async def test_lote_de_la_api_con_catalogo_viejo_se_reintenta(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La API validó con un catálogo de otra generación: recarga y reintenta una vez."""
    from tests.graph_api_helpers import add, new_graph, post

    rt: CatalogRuntime = app.state.catalog_rt
    old_catalog, old_registry, old_gen = rt.catalog, rt.registry, rt.generation
    await install_ok(admin)
    rt.catalog, rt.registry, rt.generation = old_catalog, old_registry, old_gen
    app.state.catalog, app.state.transforms = old_catalog, old_registry
    monkeypatch.setattr(rt, "check_seconds", 3600.0)  # el middleware no se entera a tiempo
    _, gid = await new_graph(admin)  # (esta petición tampoco recarga)
    assert app.state.catalog is old_catalog
    r = await post(admin, gid, 0, add("W-7", type_id="acme.Widget"))
    assert r.status_code == 200, r.text
    assert "acme.Widget" in app.state.catalog
