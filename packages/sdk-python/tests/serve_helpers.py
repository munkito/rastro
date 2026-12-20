"""Paquete de prueba y cliente ASGI para las pruebas de `rastro-sdk serve`."""

from pathlib import Path

import httpx
import yaml

from rastro_sdk.serve import create_app

TOKEN = "t" * 40
AUTH = {"Authorization": f"Bearer {TOKEN}"}

MODULE = """
import asyncio
from rastro_sdk import transform


@transform(
    id="demo.fuente.eco", active=False, input="rastro.Domain", outputs=["rastro.Phrase"],
    version="1.2.0", display_name="Eco", description="Repite",
    settings={
        "prefijo": {"type": "string", "default": "Hola"},
        "veces": {"type": "integer", "default": 2},
        "umbral": {"type": "number"},
        "fuerte": {"type": "boolean", "default": False},
    },
)
async def eco(entity, ctx):
    ctx.log("info", "eco")
    out = [ctx.entity("rastro.Phrase", f"{ctx.settings['prefijo']} {entity.value} {i}",
                      link_label="eco") for i in range(ctx.settings["veces"])]
    ctx.settings["_vistos"] = sorted(ctx.settings)
    return out


@transform(id="demo.fuente.rompe", active=True, input=["rastro.Domain", "rastro.Phrase"],
           outputs=["rastro.Phrase"], version="1.0.0", personal_data=True)
async def rompe(entity, ctx):
    raise ValueError("ñandú " + "x" * 800)


@transform(id="demo.fuente.lento", active=False, input="rastro.Domain",
           outputs=["rastro.Phrase"], version="1.0.0", timeout=0.05)
async def lento(entity, ctx):
    await asyncio.sleep(5)
    return []


@transform(id="demo.fuente.interno", active=False, input="rastro.Domain",
           outputs=["rastro.Phrase"], version="1.0.0", timeout=5)
async def interno(entity, ctx):
    raise TimeoutError("plazo de un servicio interno")


@transform(id="demo.fuente.malo", active=False, input="rastro.Domain",
           outputs=["rastro.Phrase"], version="1.0.0")
async def malo(entity, ctx):
    return [ctx.entity("rastro.Phrase", "x", properties={"o": object()})]


@transform(id="demo.fuente.muchos", active=False, input="rastro.Domain",
           outputs=["rastro.Phrase"], version="1.0.0", timeout=500)
async def muchos(entity, ctx):
    return [ctx.entity("rastro.Phrase", str(i)) for i in range(50)]
"""


def make_package(root: Path, module: str = MODULE, pkg_id: str = "demo") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    manifest = {
        "id": pkg_id, "version": "3.1.0", "contract": 1, "name": "Demo", "author": "t",
        "license": "MIT", "transforms": ["transforms/fuente.py"],
    }  # fmt: skip
    (root / "package.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    (root / "transforms").mkdir(exist_ok=True)
    (root / "transforms" / "fuente.py").write_text(module, encoding="utf-8")
    return root


def client_for(package_dir: Path, token: str = TOKEN) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=create_app(package_dir, token))
    return httpx.AsyncClient(transport=transport, base_url="http://remoto")


def run_body(**over: object) -> dict[str, object]:
    body: dict[str, object] = {
        "entity": {"type": "rastro.Domain", "value": "example.com", "properties": {}},
        "settings": {},
        "limit": 12,
        "case_id_hash": "ab" * 32,
    }
    body.update(over)
    return body
