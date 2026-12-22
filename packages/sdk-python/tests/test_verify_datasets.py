"""Reglas del verificador de F6b-1 (D2 y D5): conjuntos de datos del manifiesto, fuente de cada
transform, conjuntos que lee y atribución obligatoria. Cada error nombra el campo."""

import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from rastro_sdk.datasets_spec import DEFAULT_MAX_BYTES_CEILING, dataset_specs
from rastro_sdk.loader import load_manifest
from rastro_sdk.verify import verify_package

CORE = Path(__file__).resolve().parents[3] / "plugins" / "core"

PARSER = """
def parse(files, settings, partition):
    yield from ()
"""
DAY = """
async def urls_for_day(day, fetch):
    return []
"""
TRANSFORM = """
from rastro_sdk import transform


@transform(id="demo.tor.ip_exit", input="rastro.IPv4Address", version="1.0.0", active=False,
           outputs=["rastro.IPv4Address"], source_id={source!r}, datasets={datasets!r})
async def ip_exit(entity, ctx):
    return []
"""


def _dataset(**over: Any) -> dict[str, Any]:
    base = {
        "id": "tor_exits",
        "display_name": "Nodos de salida de Tor",
        "source": "tor",
        "mode": "snapshot",
        "urls": ["https://check.torproject.org/torbulkexitlist"],
        "hosts": ["check.torproject.org"],
        "refresh": "1h",
        "max_bytes": 1_048_576,
        "max_records": 50_000,
        "parser": "datasets/tor.py:parse",
        "settings": {},
        "enabled_by_default": True,
    }
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


def _package(
    root: Path,
    *,
    pkg_id: str = "demo",
    datasets: list[dict[str, Any]] | None = None,
    sources: list[dict[str, Any]] | None = None,
    transform_src: str | None = None,
    depends: list[dict[str, str]] | None = None,
    parser_src: str = PARSER,
) -> Path:
    path = root / pkg_id
    (path / "tests").mkdir(parents=True)
    (path / "datasets").mkdir()
    (path / "datasets" / "tor.py").write_text(parser_src)
    (path / "datasets" / "borme.py").write_text(DAY + PARSER)
    manifest: dict[str, Any] = {
        "id": pkg_id,
        "version": "0.1.0",
        "contract": 1,
        "name": "Demo",
        "author": "Rastro",
        "license": "MIT",
        "depends": depends if depends is not None else [{"id": "core", "version": ">=1.0.0"}],
        "sources": sources
        if sources is not None
        else [
            {
                "id": "tor",
                "auth": "none",
                "docs_url": "https://metrics.torproject.org/",
                "license": "CC0",
                "test_call": f"{pkg_id}.tor.ip_exit",
            }
        ],
        "datasets": datasets if datasets is not None else [_dataset()],
    }
    if transform_src is not None:
        (path / "transforms").mkdir()
        (path / "transforms" / "tor.py").write_text(transform_src)
        manifest["transforms"] = ["transforms/tor.py"]
    (path / "package.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True))
    return path


def _problems(path: Path) -> list[str]:
    return verify_package(path, [CORE]).problems


def test_valid_dataset_package(tmp_path: Path) -> None:
    src = TRANSFORM.format(source="tor", datasets=["demo.tor_exits"])
    report = verify_package(_package(tmp_path, transform_src=src), [CORE])
    assert report.ok, report.problems
    assert report.datasets == 1 and report.transforms == 1
    spec = dataset_specs(load_manifest(tmp_path / "demo"))[0]
    assert spec.id == "demo.tor_exits" and spec.refresh_seconds == 3600


def test_dependency_found_in_sibling_folder(tmp_path: Path) -> None:
    shutil.copytree(CORE, tmp_path / "core")
    report = verify_package(_package(tmp_path))
    assert report.ok, report.problems


@pytest.mark.parametrize(
    ("over", "needle"),
    [
        ({"hosts": None}, "hosts"),
        ({"hosts": []}, "hosts"),
        ({"refresh": "5m"}, "refresh"),
        ({"refresh": "8d"}, "refresh"),
        ({"refresh": "1w"}, "refresh"),
        ({"max_bytes": DEFAULT_MAX_BYTES_CEILING + 1}, "max_bytes"),
        ({"max_bytes": 512 * 1024 * 1024}, "max_bytes"),
        ({"max_records": 2_000_001}, "max_records"),
        ({"parser": "datasets/nope.py:parse"}, "parser"),
        ({"parser": "datasets/tor.py:nope"}, "parser"),
        ({"parser": "transforms/tor.py:parse"}, "parser"),
        ({"source": "otra"}, "source"),
        ({"urls": ["http://check.torproject.org/x"]}, "urls"),
        ({"urls": ["https://evil.example/x"]}, "urls"),
        ({"urls": ["https://u:p@check.torproject.org/x"]}, "urls"),
        ({"urls": []}, "urls"),
        ({"day_urls": "datasets/borme.py:urls_for_day"}, "day_urls"),
        ({"mode": "daily", "urls": []}, "day_urls"),
        ({"settings": {"t": {"type": "string", "admin_only": False}}}, "settings"),
        ({"settings": {"t": {"type": "blob"}}}, "settings"),
        ({"extra": 1}, "extra"),
    ],
)
def test_dataset_problems_name_the_field(tmp_path: Path, over: dict[str, Any], needle: str) -> None:
    problems = _problems(_package(tmp_path, datasets=[_dataset(**over)]))
    assert problems and any(needle in p for p in problems), problems


def test_daily_dataset_ok(tmp_path: Path) -> None:
    daily = _dataset(
        id="borme",
        mode="daily",
        urls=[],
        day_urls="datasets/borme.py:urls_for_day",
        parser="datasets/borme.py:parse",
        settings={"backfill_days": {"type": "integer", "default": 90}},
        enabled_by_default=False,
    )
    path = _package(tmp_path, datasets=[daily])
    assert _problems(path) == []
    spec = dataset_specs(load_manifest(path))[0]
    assert spec.settings["backfill_days"]["admin_only"] is True
    assert spec.settings_defaults() == {"backfill_days": 90}
    assert not spec.enabled_by_default


@pytest.mark.parametrize(
    ("src", "needle"),
    [
        ("async def parse(files, settings, partition):\n    return []\n", "async"),
        ("def parse(files):\n    return []\n", "files, settings, partition"),
        ("raise RuntimeError('boom')\n", "boom"),
        ("parse = 3\n", "no es una función"),
    ],
)
def test_parser_shape(tmp_path: Path, src: str, needle: str) -> None:
    problems = _problems(_package(tmp_path, parser_src=src))
    assert any(needle in p and "parser" in p for p in problems), problems


def test_urls_for_day_must_be_async(tmp_path: Path) -> None:
    path = _package(
        tmp_path,
        datasets=[
            _dataset(mode="daily", urls=[], day_urls="datasets/tor.py:parse"),
        ],
    )
    assert any("urls_for_day debe ser async" in p for p in _problems(path))


def test_repeated_dataset_id(tmp_path: Path) -> None:
    problems = _problems(_package(tmp_path, datasets=[_dataset(), _dataset()]))
    assert any("id repetido" in p for p in problems)


def test_transform_source_must_exist(tmp_path: Path) -> None:
    src = TRANSFORM.format(source="otra", datasets=[])
    problems = _problems(_package(tmp_path, transform_src=src))
    assert any("source_id otra" in p for p in problems), problems


def test_transform_reads_foreign_dataset(tmp_path: Path) -> None:
    src = TRANSFORM.format(source="tor", datasets=["sanctions.eu_fsf"])
    problems = _problems(_package(tmp_path, transform_src=src))
    assert any("sanctions.eu_fsf es de otro paquete" in p for p in problems), problems


def test_transform_reads_undeclared_own_dataset(tmp_path: Path) -> None:
    src = TRANSFORM.format(source="tor", datasets=["demo.otro"])
    problems = _problems(_package(tmp_path, transform_src=src))
    assert any("demo.otro no está declarado en demo" in p for p in problems), problems


def test_transform_reads_dependency_dataset(tmp_path: Path) -> None:
    base = _package(tmp_path, pkg_id="base")
    src = TRANSFORM.format(source="tor", datasets=["base.tor_exits"])
    deps = [{"id": "core", "version": ">=1.0.0"}, {"id": "base", "version": ">=0.1.0"}]
    path = _package(tmp_path, transform_src=src, depends=deps)
    assert verify_package(path, [CORE, base]).problems == []
    missing = TRANSFORM.format(source="tor", datasets=["base.nada"])
    other = _package(tmp_path / "b", transform_src=missing, depends=deps)
    assert any(
        "base.nada no está declarado" in p for p in verify_package(other, [CORE, base]).problems
    )


def test_attribution_required(tmp_path: Path) -> None:
    source = {
        "id": "tor",
        "auth": "none",
        "docs_url": "https://www.boe.es/",
        "license": "Reutilización con atribución",
        "test_call": "demo.tor.ip_exit",
        "attribution_required": True,
    }
    problems = _problems(_package(tmp_path, sources=[source]))
    assert any("attribution es obligatoria" in p for p in problems), problems
    source["attribution"] = "Fuente: Agencia Estatal Boletín Oficial del Estado"
    assert _problems(_package(tmp_path / "ok", sources=[source])) == []


@pytest.mark.parametrize(
    ("over", "needle"),
    [
        ({"user_agent": "bot"}, "user_agent"),
        ({"rate_limits": ["10/min"]}, "rate_limits"),
        ({"rate_limits": ["0/s"]}, "rate_limits"),
        ({"daily_quota": 0}, "daily_quota"),
        ({"concurrency": 0}, "concurrency"),
        ({"attribution": "x" * 501}, "attribution"),
    ],
)
def test_source_fields(tmp_path: Path, over: dict[str, Any], needle: str) -> None:
    source = {
        "id": "tor",
        "auth": "none",
        "docs_url": "https://x",
        "license": "CC0",
        "test_call": "demo.tor.ip_exit",
        **over,
    }
    problems = _problems(_package(tmp_path, sources=[source]))
    assert any(needle in p for p in problems), problems


def test_source_fields_ok(tmp_path: Path) -> None:
    source = {
        "id": "tor",
        "auth": "none",
        "docs_url": "https://x",
        "license": "CC0",
        "test_call": "demo.tor.ip_exit",
        "user_agent": "contact",
        "rate_limits": ["2/s", "25/h"],
        "daily_quota": 100,
        "concurrency": 1,
        "attribution": "Datos de ejemplo",
    }
    assert _problems(_package(tmp_path, sources=[source])) == []
