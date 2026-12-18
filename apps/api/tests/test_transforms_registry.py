"""Transforms instalados, aplicables por herencia y activación por paquete o transform (F2-14)."""

from pathlib import Path

import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import load_catalog_service
from rastro_api.core.transforms.registry import TransformRegistry, load_registry
from rastro_api.db.base import get_engine
from rastro_api.db.transform_models import PackageState, TransformSettings

ROOT = Path(__file__).resolve().parents[3] / "plugins"

DEMO = """
from rastro_sdk import transform


@transform(id="demo.x.dns_to_ip", input="rastro.DNSName", outputs=["rastro.IPv4Address"],
           version="1.0.0")
async def dns_to_ip(entity, ctx):
    return []


@transform(id="demo.x.any", input="rastro.Unknown", outputs=["rastro.Phrase"], version="1.0.0")
async def anything(entity, ctx):
    return []
"""


def registry(tmp_path: Path, default: bool = True) -> TransformRegistry:
    plugins = tmp_path / "plugins"
    plugins.mkdir()
    (plugins / "core").symlink_to(ROOT / "core")
    demo = plugins / "demo"
    (demo / "transforms").mkdir(parents=True)
    (demo / "tests").mkdir()
    manifest = {
        "id": "demo",
        "version": "1.0.0",
        "contract": 1,
        "name": "Demo",
        "author": "a",
        "license": "MIT",
        "enabled_by_default": default,
        "transforms": ["transforms/x.py"],
    }
    (demo / "package.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    (demo / "transforms" / "x.py").write_text(DEMO, encoding="utf-8")
    return load_registry(load_catalog_service(plugins), plugins)


def test_aplicables_con_herencia(tmp_path: Path) -> None:
    reg = registry(tmp_path)
    every = {s.id for s in reg.all()}
    assert {"demo.x.dns_to_ip", "demo.x.any"} <= every
    mx = [s.id for s in reg.applicable("rastro.MXRecord", every)]
    assert "demo.x.dns_to_ip" in mx and "demo.x.any" in mx
    ip = [s.id for s in reg.applicable("rastro.IPv4Address", every)]
    assert "demo.x.dns_to_ip" not in ip and "demo.x.any" in ip
    assert reg.applicable("rastro.MXRecord", set()) == []


async def test_activacion_por_paquete_y_por_transform(tmp_path: Path, started_app: None) -> None:
    reg = registry(tmp_path, default=False)
    async with AsyncSession(get_engine()) as db:
        assert "demo.x.any" not in await reg.enabled_ids(db)
        db.add(PackageState(id="demo", enabled=True))
        await db.commit()
        assert {"demo.x.any", "demo.x.dns_to_ip"} <= await reg.enabled_ids(db)
        db.add(TransformSettings(transform_id="demo.x.any", enabled=False, settings={}))
        await db.commit()
        enabled = await reg.enabled_ids(db)
        assert "demo.x.any" not in enabled and "demo.x.dns_to_ip" in enabled
