"""Paquete de prueba con conjuntos de datos (F6b-1 · E1b), escrito en una carpeta temporal.

`dtest` declara tres conjuntos:

- `dtest.lista` (snapshot, `lista.example`): CSV `clave;nombre;tipo;alias|alias`. El setting
  `behavior` hace que el analizador se porte mal a propósito: `oom` (reserva 2 GiB), `loop`
  (bucle sin fin), `raise`, `bad` (registros inválidos), `noise` (imprime sin parar), `many`.
- `dtest.contacto` (snapshot, fuente `user_agent: contact`).
- `dtest.dias` (daily, apagado por defecto): un fichero por día que devuelve `urls_for_day`.
"""

from pathlib import Path
from typing import Any

import yaml

from rastro_api.core.datasets.refresh import RefreshDeps
from rastro_api.core.datasets.registry import DatasetRegistry, load_dataset_registry
from rastro_api.db.base import get_engine

URL = "https://lista.example/l.csv"
CONTACT_URL = "https://sec.example/tickers.csv"

PARSER = """
import sys


def parse(files, settings, partition):
    from rastro_sdk.datasets import DatasetRecordIn

    behavior = settings.get("behavior", "ok")
    if behavior == "oom":
        blob = bytearray(2 * 1024 ** 3)
        yield DatasetRecordIn(key="x", name=str(len(blob)))
    if behavior == "loop":
        while True:
            pass
    if behavior == "raise":
        raise ValueError("valor secreto del registro 12345")
    if behavior == "noise":
        while True:
            sys.stdout.write("ruido " * 1000)
    if behavior == "many":
        for i in range(1000):
            yield DatasetRecordIn(key=f"k{i}", name=f"n{i}")
        return
    for path in files.values():
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            key, name, kind, aliases = (line.split(";") + ["", "", ""])[:4]
            if behavior == "bad" and key.startswith("b"):
                yield DatasetRecordIn(key="", name=name)
                continue
            if behavior == "big" and key.startswith("b"):
                yield DatasetRecordIn(key=key, name=name, data={"x": "a" * 17 * 1024})
                continue
            yield DatasetRecordIn(
                key=key,
                name=name,
                kind=kind or "other",
                aliases=tuple(a for a in aliases.split("|") if a),
                data={"key": key, "partition": partition},
            )
"""

DAY = """
async def urls_for_day(day, fetch):
    index = (await fetch("https://dias.example/index/" + day.isoformat())).decode()
    return [u for u in index.split() if u]
"""

TRANSFORM = """
from rastro_sdk import transform


@transform(id="dtest.cuota.get", input="rastro.Domain", version="1.0.0", active=True,
           outputs=["rastro.Phrase"], source_id="cuota")
async def cuota(entity, ctx):
    r = await ctx.http.get("https://cuota.example/" + entity.value)
    return [ctx.entity("rastro.Phrase", f"cuota {r.status_code}")]


@transform(id="dtest.sec.get", input="rastro.Domain", version="1.0.0", active=True,
           outputs=["rastro.Phrase"], source_id="sec")
async def sec(entity, ctx):
    r = await ctx.http.get("https://sec.example/q")
    return [ctx.entity("rastro.Phrase", "ua " + r.request.headers["User-Agent"])]


@transform(id="dtest.lista.buscar", input="rastro.Person", version="1.0.0", active=True,
           display_name="Buscar en la lista", outputs=["rastro.Phrase"], source_id="lista",
           datasets=["dtest.lista"])
async def buscar(entity, ctx):
    hits = await ctx.datasets.search("dtest.lista", entity.value, min_score=60)
    return [ctx.entity("rastro.Phrase", f"{h.name} ({h.score})") for h in hits]
"""


def write_package(root: Path, **over: Any) -> Path:
    path = root / "dtest"
    (path / "datasets").mkdir(parents=True)
    (path / "transforms").mkdir()
    (path / "tests").mkdir()
    (path / "datasets" / "lista.py").write_text(PARSER)
    (path / "datasets" / "dias.py").write_text(DAY + PARSER)
    (path / "transforms" / "lista.py").write_text(TRANSFORM)
    source = {"auth": "none", "docs_url": "https://lista.example", "license": "CC0",
              "test_call": "dtest.lista.buscar"}  # fmt: skip
    manifest: dict[str, Any] = {
        "id": "dtest",
        "version": "0.1.0",
        "contract": 1,
        "name": "Prueba de conjuntos",
        "author": "Rastro",
        "license": "MIT",
        "depends": [{"id": "core", "version": ">=1.0.0"}],
        "sources": [
            {"id": "lista", **source, "attribution": "Datos de Lista (CC0)"},
            {"id": "sec", **source, "user_agent": "contact"},
            {"id": "dias", **source},
            {"id": "cuota", **source, "rate_limits": ["50/s"], "daily_quota": 2, "concurrency": 1},
        ],
        "transforms": ["transforms/lista.py"],
        "datasets": [
            {
                "id": "lista",
                "display_name": "Lista de prueba",
                "source": "lista",
                "mode": "snapshot",
                "urls": [URL],
                "hosts": ["lista.example"],
                "refresh": "1h",
                "max_bytes": over.get("max_bytes", 4096),
                "max_records": over.get("max_records", 100),
                "parser": "datasets/lista.py:parse",
                "settings": {"behavior": {"type": "string", "default": "ok"}},
            },
            {
                "id": "contacto",
                "display_name": "Con contacto",
                "source": "sec",
                "mode": "snapshot",
                "urls": [CONTACT_URL],
                "hosts": ["sec.example"],
                "refresh": "1d",
                "max_bytes": 4096,
                "max_records": 100,
                "parser": "datasets/lista.py:parse",
            },
            {
                "id": "dias",
                "display_name": "Por días",
                "source": "dias",
                "mode": "daily",
                "hosts": ["dias.example"],
                "refresh": "1d",
                "max_bytes": 4096,
                "max_records": 100,
                "parser": "datasets/dias.py:parse",
                "day_urls": "datasets/dias.py:urls_for_day",
                "settings": {"backfill_days": {"type": "integer", "default": 3}},
                "enabled_by_default": False,
            },
        ],
        "enabled_by_default": True,
    }
    (path / "package.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True))
    return path


def transforms_in(root: Path) -> Any:
    """Registro de transforms con `core` y `dtest` (para el job del worker)."""
    from rastro_api.core.catalog.service import load_catalog_service
    from rastro_api.core.transforms.registry import load_registry
    from tests.transform_fixtures import ROOT

    root.mkdir(parents=True, exist_ok=True)
    if not (root / "core").exists():
        (root / "core").symlink_to(ROOT / "core")
    if not (root / "dtest").exists():
        write_package(root)
    return load_registry(load_catalog_service(root), root)


def registry_in(root: Path, **over: Any) -> DatasetRegistry:
    write_package(root, **over)
    return load_dataset_registry(root)


def deps(registry: DatasetRegistry, tmp: Path, **over: Any) -> RefreshDeps:
    base: dict[str, Any] = {
        "engine": get_engine(),
        "registry": registry,
        "contact_email": "osint@ejemplo.es",
        "mem_mb": 512,
        "parse_timeout": 30.0,
        "tmp_root": str(tmp),
    }
    base.update(over)
    return RefreshDeps(**base)


CSV = "a1;Pérez García, Ana;person;Ana P. García\na2;ACME Holdings SL;organization;\n"


async def wipe_datasets() -> None:
    from sqlalchemy import text

    async with get_engine().begin() as conn:
        await conn.execute(text("TRUNCATE datasets CASCADE"))
