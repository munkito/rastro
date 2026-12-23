"""Paquete de transforms de prueba (`demo`) montado junto a `core` en una carpeta temporal."""

from pathlib import Path
from typing import Any

import yaml

from rastro_api.core.catalog.service import load_catalog_service
from rastro_api.core.transforms.registry import TransformRegistry, load_registry

ROOT = Path(__file__).resolve().parents[3] / "plugins"

DEMO = """
import asyncio

from rastro_sdk import transform


@transform(id="demo.x.dns_to_ip", active=False, input="rastro.DNSName",
           outputs=["rastro.IPv4Address"], version="1.0.0",
           settings={"n": {"type": "integer", "default": 2}})
async def dns_to_ip(entity, ctx):
    ctx.log("info", "resolviendo " + entity.value)
    ctx.raw(b"respuesta", "https://dns.example/" + entity.value)
    return [ctx.entity("rastro.IPv4Address", f"192.0.2.{i}", link_label="A")
            for i in range(1, ctx.settings["n"] + 1)]


@transform(id="demo.x.any", active=False, input="rastro.Unknown", outputs=["rastro.Phrase"],
           version="1.0.0")
async def anything(entity, ctx):
    return []


@transform(id="demo.x.personal", active=True, input="rastro.Domain",
           outputs=["rastro.EmailAddress"], version="1.0.0", personal_data=True)
async def personal(entity, ctx):
    return [ctx.entity("rastro.EmailAddress", "ana@" + entity.value)]


@transform(id="demo.x.disclaimer", active=False, input="rastro.Domain", outputs=["rastro.Phrase"],
           version="1.0.0", disclaimer="Acepto las condiciones de la fuente")
async def with_disclaimer(entity, ctx):
    return []


@transform(id="demo.x.keyed", active=False, input="rastro.Domain", outputs=["rastro.Phrase"],
           version="1.0.0", requires_api_key="demokey")
async def keyed(entity, ctx):
    return [ctx.entity("rastro.Phrase", "clave de " + str(len(ctx.api_key or "")))]


@transform(id="demo.x.optkey", active=False, input="rastro.Domain", outputs=["rastro.Phrase"],
           version="1.0.0", optional_api_key="demokey")
async def optkey(entity, ctx):
    return [ctx.entity("rastro.Phrase", "opcional " + ("con" if ctx.api_key else "sin") + " clave")]


@transform(id="demo.x.slow", active=False, input="rastro.Domain", outputs=["rastro.Phrase"],
           version="1.0.0", timeout=0.2)
async def slow(entity, ctx):
    await asyncio.sleep(5)
    return []


@transform(id="demo.x.boom", active=False, input="rastro.Domain", outputs=["rastro.Phrase"],
           version="1.0.0", requires_api_key="demokey")
async def boom(entity, ctx):
    raise RuntimeError("fallo de la fuente con clave " + str(ctx.api_key))
"""


def demo_registry(
    tmp_path: Path, default: bool = True, details: list[dict[str, Any]] | None = None
) -> TransformRegistry:
    """`details`: `entity_details` del manifiesto de `demo` (F6c)."""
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
    if details is not None:
        manifest["entity_details"] = details
    (demo / "package.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    (demo / "transforms" / "x.py").write_text(DEMO, encoding="utf-8")
    return load_registry(load_catalog_service(plugins), plugins)
