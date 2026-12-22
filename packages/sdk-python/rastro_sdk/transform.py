"""Decorador `@transform` (F2-01): valida la especificación al importar el módulo del paquete."""

import inspect
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from rastro_sdk.results import InEntity, OutEntity

TransformFunc = Callable[[InEntity, Any], Awaitable[Sequence[OutEntity]]]

ID_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
TYPE_RE = re.compile(r"^[a-z][a-z0-9_]*\.[A-Za-z][A-Za-z0-9_]*$")
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$")
RATE_RE = re.compile(r"^([1-9]\d*)/([smh])$")
# fuente del propio paquete (`sources[].id`) y conjunto de datos completo (`paquete.nombre`)
SOURCE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
DATASET_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}\.[a-z][a-z0-9_]{0,31}$")
MAX_TRANSFORM_DATASETS = 10
SETTING_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
}
REQUIRED = ("id", "input", "version", "active")
ATTR = "__rastro_transform__"


class TransformSpecError(ValueError):
    """Especificación de transform inválida. El mensaje nombra el campo."""


@dataclass(frozen=True)
class TransformSpec:
    id: str
    version: str
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    display_name: str
    description: str
    source: str
    settings: Mapping[str, Mapping[str, Any]]
    requires_api_key: str | None
    optional_api_key: str | None
    disclaimer: str | None
    rate_limit: str | None
    personal_data: bool
    active: bool
    timeout: float
    cache_ttl: int
    transform_set: str
    func: TransformFunc = field(compare=False, repr=False)
    # Declara que el transform necesita llegar a las redes internas que el admin abrió con
    # `RASTRO_EGRESS_ALLOW` (por defecto no: F6 seg. F23).
    needs_egress: bool = False
    # F6b-1: fuente del paquete (`sources[].id`) para la atribución, el User-Agent con contacto y
    # los límites compartidos (D4 a D6), y conjuntos de datos que lee con `ctx.datasets` (D2)
    source_id: str | None = None
    datasets: tuple[str, ...] = ()

    def settings_defaults(self) -> dict[str, Any]:
        return {k: v["default"] for k, v in self.settings.items() if "default" in v}


def _fail(name: str, msg: str) -> TransformSpecError:
    return TransformSpecError(f"{name}: {msg}")


def _types(name: str, raw: object, *, allow_empty: bool) -> tuple[str, ...]:
    items = (raw,) if isinstance(raw, str) else tuple(raw) if isinstance(raw, list | tuple) else ()
    if not items and not allow_empty:
        raise _fail(name, "hace falta al menos un tipo de entidad")
    for t in items:
        if not isinstance(t, str) or not TYPE_RE.fullmatch(t):
            raise _fail(name, f"tipo de entidad inválido {t!r} (forma paquete.Tipo)")
    return items


def _settings(raw: object) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, Mapping):
        raise _fail("settings", "debe ser un diccionario")
    out: dict[str, dict[str, Any]] = {}
    for key, decl in raw.items():
        if not isinstance(decl, Mapping) or decl.get("type") not in SETTING_TYPES:
            raise _fail("settings", f"{key}: type debe ser {', '.join(SETTING_TYPES)}")
        kinds = SETTING_TYPES[decl["type"]]
        default = decl.get("default")
        bad_bool = isinstance(default, bool) and decl["type"] != "boolean"
        if "default" in decl and (not isinstance(default, kinds) or bad_bool):
            raise _fail("settings", f"{key}: el valor por defecto no es {decl['type']}")
        if not isinstance(decl.get("admin_only", False), bool):
            raise _fail("settings", f"{key}: admin_only debe ser booleano")
        out[str(key)] = dict(decl)
    return out


def _datasets(raw: object) -> tuple[str, ...]:
    if isinstance(raw, str) or not isinstance(raw, list | tuple):
        raise _fail("datasets", "debe ser una lista de ids paquete.conjunto")
    if len(raw) > MAX_TRANSFORM_DATASETS:
        raise _fail("datasets", f"como mucho {MAX_TRANSFORM_DATASETS}")
    for item in raw:
        if not isinstance(item, str) or not DATASET_ID_RE.fullmatch(item):
            raise _fail("datasets", f"{item!r} no es un id paquete.conjunto")
    if len(set(raw)) != len(raw):
        raise _fail("datasets", "ids repetidos")
    return tuple(raw)


def transform(
    *,
    id: str | None = None,
    input: str | Sequence[str] | None = None,
    version: str | None = None,
    outputs: Sequence[str] = (),
    display_name: str = "",
    description: str = "",
    source: str = "",
    settings: Mapping[str, Mapping[str, Any]] | None = None,
    requires_api_key: str | None = None,
    optional_api_key: str | None = None,
    disclaimer: str | None = None,
    rate_limit: str | None = None,
    personal_data: bool = False,
    active: bool | None = None,
    timeout: float = 30.0,
    cache_ttl: int = 86400,
    transform_set: str | None = None,
    needs_egress: bool = False,
    source_id: str | None = None,
    datasets: Sequence[str] = (),
) -> Callable[[TransformFunc], TransformFunc]:
    """Marca una función `async (entity, ctx) -> list[OutEntity]` como transform del paquete."""
    given = {"id": id, "input": input, "version": version, "active": active}
    for name in REQUIRED:
        if given[name] is None:
            raise _fail(name, "es obligatorio")
    assert id is not None and version is not None
    if not ID_RE.fullmatch(id):
        raise _fail("id", f"{id!r} no sigue paquete.fuente.accion en minúsculas")
    if not isinstance(active, bool):
        raise _fail("active", "debe ser True (deja rastro en el objetivo) o False")
    if optional_api_key is not None and (
        not isinstance(optional_api_key, str) or not optional_api_key
    ):
        raise _fail("optional_api_key", "debe ser el id de una fuente")
    if optional_api_key and requires_api_key:
        raise _fail("optional_api_key", "no se combina con requires_api_key")
    if not SEMVER_RE.fullmatch(version):
        raise _fail("version", f"{version!r} no es semver (x.y.z)")
    inputs = _types("input", input, allow_empty=False)
    outs = _types("outputs", list(outputs), allow_empty=False)
    if rate_limit is not None and not RATE_RE.fullmatch(rate_limit):
        raise _fail("rate_limit", f"{rate_limit!r} debe ser N/s, N/m o N/h con N > 0")
    if isinstance(timeout, bool) or not isinstance(timeout, int | float) or timeout <= 0:
        raise _fail("timeout", "debe ser un número de segundos mayor que 0")
    if isinstance(cache_ttl, bool) or not isinstance(cache_ttl, int) or cache_ttl < 0:
        raise _fail("cache_ttl", "debe ser un entero de segundos (0 = sin caché)")
    if not isinstance(needs_egress, bool):
        raise _fail("needs_egress", "debe ser True o False")
    if source_id is not None and (
        not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id)
    ):
        raise _fail("source_id", f"{source_id!r} no es el id de una fuente del paquete")
    reads = _datasets(datasets)
    decl = _settings(settings or {})

    def wrap(func: TransformFunc) -> TransformFunc:
        if not inspect.iscoroutinefunction(func):
            raise _fail("func", f"{id} debe ser una función async")
        spec = TransformSpec(
            id=id,
            version=version,
            inputs=inputs,
            outputs=outs,
            display_name=display_name or id,
            description=description,
            source=source,
            settings=decl,
            requires_api_key=requires_api_key,
            optional_api_key=optional_api_key,
            disclaimer=disclaimer,
            rate_limit=rate_limit,
            personal_data=bool(personal_data),
            active=active,
            timeout=float(timeout),
            cache_ttl=cache_ttl,
            transform_set=transform_set or id.rsplit(".", 1)[0],
            func=func,
            needs_egress=needs_egress,
            source_id=source_id,
            datasets=reads,
        )
        setattr(func, ATTR, spec)
        return func

    return wrap


def spec_of(func: object) -> TransformSpec:
    spec = getattr(func, ATTR, None)
    if not isinstance(spec, TransformSpec):
        raise TransformSpecError(f"{func!r} no está decorada con @transform")
    return spec
