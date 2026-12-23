"""Conjuntos de datos que declara un paquete (`datasets` de `package.yaml`; F6b-1 D2, ADR 0015).

`dataset_specs(pkg)` valida lo que el JSON Schema no puede (intervalo en rango, techo de bytes,
URL en `https` y en `hosts`, fuente declarada, settings) y devuelve `DatasetSpec`; los problemas
nombran el conjunto y el campo. `load_dataset_function` importa el analizador o `urls_for_day` del
paquete (`datasets/<módulo>.py:<función>`), igual que los transforms.
"""

import importlib
import inspect
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import Package
from rastro_sdk.transform import TransformSpecError, _settings
from rastro_sdk.transforms_loader import _mount, _purge

MIN_REFRESH = 15 * 60
MAX_REFRESH = 7 * 86400
# techo de `max_bytes` por defecto (RASTRO_DATASET_MAX_BYTES); el núcleo pasa el suyo
DEFAULT_MAX_BYTES_CEILING = 64 * 1024 * 1024
# modo file (F6b-3, ADR 0017): un único fichero binario (GeoLite2 City pasa de 64 MiB)
FILE_MAX_BYTES_CEILING = 128 * 1024 * 1024
FILE_FORMATS = ("mmdb",)
UNITS = {"m": 60, "h": 3600, "d": 86400}


@dataclass(frozen=True)
class DatasetSpec:
    id: str  # completo: <paquete>.<nombre>
    package: str
    name: str
    display_name: str
    source: str  # id de la fuente dentro del paquete
    mode: str  # snapshot | daily | file
    urls: tuple[str, ...]
    hosts: tuple[str, ...]
    refresh_seconds: int
    max_bytes: int
    max_records: int
    parser: str  # datasets/<módulo>.py:<función>
    day_urls: str | None
    settings: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    enabled_by_default: bool = True
    display_name_en: str | None = None
    description: str = ""
    format: str | None = None  # modo file: formato del fichero (mmdb)
    auth: str = "none"  # none | source_key: la clave de la fuente, en Basic (ADR 0017)

    def settings_defaults(self) -> dict[str, Any]:
        return {k: v["default"] for k, v in self.settings.items() if "default" in v}


def refresh_seconds(raw: str) -> int:
    """`15m`, `1h`, `7d`… en segundos. ValueError si no tiene esa forma."""
    if len(raw) < 2 or raw[-1] not in UNITS or not raw[:-1].isdigit():
        raise ValueError(raw)
    return int(raw[:-1]) * UNITS[raw[-1]]


def _url_problem(url: str, hosts: tuple[str, ...]) -> str | None:
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return f"{url!r} no es una URL"
    if parts.scheme != "https":
        return f"{url!r}: solo https"
    if parts.username or parts.password or parts.port not in (None, 443):
        return f"{url!r}: sin usuario, contraseña ni otro puerto"
    if host not in hosts:
        return f"{url!r}: el host {host} no está en hosts"
    return None


def _settings_problems(raw: object) -> tuple[dict[str, dict[str, Any]], list[str]]:
    try:
        decl = _settings(raw if raw is not None else {})
    except TransformSpecError as exc:
        return {}, [str(exc)]
    problems = [
        f"settings: {k}: los settings de un conjunto son siempre admin_only"
        for k, v in decl.items()
        if v.get("admin_only") is False
    ]
    for v in decl.values():
        v["admin_only"] = True
    return decl, problems


def _file_problems(raw: Mapping[str, Any], urls: tuple[str, ...]) -> list[str]:
    """Reglas del modo `file` y de `format` (F6b-3 D3)."""
    problems: list[str] = []
    if raw["mode"] != "file":
        if raw.get("format") is not None:
            problems.append("format: solo en modo file")
        return problems
    if raw.get("format") not in FILE_FORMATS:
        problems.append(f"format: un conjunto file necesita format ({', '.join(FILE_FORMATS)})")
    if len(urls) != 1:
        problems.append("urls: un conjunto file descarga exactamente una URL")
    if raw.get("day_urls"):
        problems.append("day_urls: solo en modo daily")
    if raw["max_bytes"] > FILE_MAX_BYTES_CEILING:
        problems.append(f"max_bytes: {raw['max_bytes']} pasa del techo ({FILE_MAX_BYTES_CEILING})")
    return problems


def _one(
    pkg: Package, raw: Mapping[str, Any], sources: Mapping[str, Mapping[str, Any]], ceiling: int
) -> tuple[DatasetSpec | None, list[str]]:
    name = str(raw["id"])
    hosts = tuple(raw["hosts"])
    urls = tuple(raw.get("urls", []))
    problems: list[str] = []
    if raw["source"] not in sources:
        problems.append(f"source: {raw['source']} no está en sources del paquete")
    try:
        seconds = refresh_seconds(str(raw["refresh"]))
    except ValueError:
        seconds = 0
    if not MIN_REFRESH <= seconds <= MAX_REFRESH:
        problems.append(f"refresh: {raw['refresh']} fuera de rango (entre 15m y 7d)")
    auth = str(raw.get("auth", "none"))
    source = sources.get(str(raw["source"]))
    if auth == "source_key" and source is not None and source.get("auth") != "api_key":
        problems.append("auth: source_key necesita una fuente con auth: api_key")
    if raw["mode"] != "file" and raw["max_bytes"] > ceiling:
        problems.append(f"max_bytes: {raw['max_bytes']} pasa del techo ({ceiling})")
    problems += _file_problems(raw, urls)
    problems += [f"urls: {p}" for u in urls if (p := _url_problem(u, hosts))]
    day_urls = raw.get("day_urls")
    if raw["mode"] == "snapshot":
        if not urls:
            problems.append("urls: un conjunto snapshot necesita al menos una URL")
        if day_urls:
            problems.append("day_urls: solo en modo daily")
    elif raw["mode"] == "daily" and not day_urls:
        problems.append("day_urls: un conjunto daily necesita urls_for_day")
    settings, setting_problems = _settings_problems(raw.get("settings"))
    problems += setting_problems
    if problems:
        return None, [f"datasets/{name}: {p}" for p in problems]
    spec = DatasetSpec(
        id=f"{pkg.id}.{name}",
        package=pkg.id,
        name=name,
        display_name=str(raw["display_name"]),
        source=str(raw["source"]),
        mode=str(raw["mode"]),
        urls=urls,
        hosts=hosts,
        refresh_seconds=seconds,
        max_bytes=int(raw["max_bytes"]),
        max_records=int(raw["max_records"]),
        parser=str(raw["parser"]),
        day_urls=day_urls,
        settings=settings,
        enabled_by_default=bool(raw.get("enabled_by_default", True)),
        display_name_en=raw.get("display_name_en"),
        description=str(raw.get("description", "")),
        format=raw.get("format"),
        auth=auth,
    )
    return spec, []


def dataset_specs(
    pkg: Package, *, max_bytes_ceiling: int = DEFAULT_MAX_BYTES_CEILING
) -> list[DatasetSpec]:
    """Conjuntos del paquete, validados. Lanza `CatalogError` con todos los problemas."""
    sources = {str(s["id"]): s for s in pkg.manifest.get("sources", [])}
    specs: list[DatasetSpec] = []
    problems: list[str] = []
    seen: set[str] = set()
    for raw in pkg.manifest.get("datasets", []):
        if raw["id"] in seen:
            problems.append(f"datasets/{raw['id']}: id repetido")
            continue
        seen.add(raw["id"])
        spec, found = _one(pkg, raw, sources, max_bytes_ceiling)
        problems += found
        if spec is not None:
            specs.append(spec)
    if problems:
        raise CatalogError([f"{pkg.id}: {p}" for p in problems])
    return specs


def load_dataset_function(pkg: Package, ref: str) -> Callable[..., Any]:
    """Importa `datasets/<módulo>.py:<función>` del paquete. Lanza `CatalogError`."""
    rel, _, func_name = ref.partition(":")
    where = f"{pkg.id}/{ref}"
    if not (pkg.path / rel).is_file():
        raise CatalogError([f"{where}: {rel} no existe"])
    base = f"rastro_plugin_{pkg.id}"
    mod_name = f"{base}.datasets.{rel.removeprefix('datasets/').removesuffix('.py')}"
    _purge(base)
    try:
        _mount(pkg, base, "datasets")
        mod = importlib.import_module(mod_name)
    except Exception as exc:  # el error del paquete se informa, no tumba la carga
        raise CatalogError(
            [f"{where}: no se puede importar ({type(exc).__name__}: {exc})"]
        ) from None
    finally:
        _purge(base)
    func = getattr(mod, func_name, None)
    if not callable(func):
        raise CatalogError([f"{where}: {func_name} no existe o no es una función"])
    return func  # type: ignore[no-any-return]


def function_problem(func: Callable[..., Any], ref: str, *, kind: str) -> str | None:
    """Forma de la función: `parse` y `extract` síncronas con 3 parámetros; `urls_for_day` async
    con 2."""
    try:
        params = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return f"{ref}: no se puede leer su firma"
    if kind == "extractor":  # modo file: escribe un fichero en `out`, no devuelve registros
        if inspect.iscoroutinefunction(func):
            return f"{ref}: el extractor no puede ser async"
        if len(params) != 3:
            return f"{ref}: el extractor recibe (files, settings, out)"
        return None
    if kind == "parser":
        if inspect.iscoroutinefunction(func):
            return f"{ref}: el analizador no puede ser async"
        if len(params) != 3:
            return f"{ref}: el analizador recibe (files, settings, partition)"
    else:
        if not inspect.iscoroutinefunction(func):
            return f"{ref}: urls_for_day debe ser async"
        if len(params) != 2:
            return f"{ref}: urls_for_day recibe (day, fetch)"
    return None
