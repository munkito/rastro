"""Validación del manifiesto `rastro-remote/1` (docs/api/remotos.md, `GET /manifest`).

Lo que invalida el manifiesto entero (otro protocolo, más de 200 transforms, más de 1 MiB, JSON
roto) lanza `ManifestError`. Lo que solo afecta a un transform (id inválido, sin `active` o
`personal_data`, tipos fuera del catálogo, settings mal declarados) lo rechaza a él con un aviso
y el resto del manifiesto se acepta. El resultado es un dict normalizado que se guarda en la BD.
"""

import json
from collections.abc import Container
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    ValidationError,
)

from rastro_sdk.transform import SEMVER_RE, SETTING_TYPES, TYPE_RE

PROTOCOL = "rastro-remote/1"
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_TRANSFORMS = 200
MAX_TIMEOUT = 60.0
DEFAULT_TIMEOUT = 30.0
MAX_SETTINGS = 50
ID_PATTERN = r"^[a-z0-9_]{1,64}$"
SERVER_NAME_PATTERN = r"^[a-z0-9_]{1,32}$"
MAX_WARNINGS_CHARS = 4000
# El protocolo admite los nombres cortos; se guardan con los del SDK (`@transform`).
SETTING_ALIASES = {"int": "integer", "float": "number", "bool": "boolean"}

ShortText = Annotated[str, Field(max_length=200)]
TypeId = Annotated[str, Field(max_length=200)]


class ManifestError(ValueError):
    """El manifiesto no vale entero. El mensaje (en español) se muestra al admin."""


class _ServerInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: Annotated[str, Field(max_length=100)] = ""
    version: Annotated[str, Field(max_length=50)] = ""


class _Manifest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    protocol: str
    server: _ServerInfo = Field(default_factory=_ServerInfo)
    transforms: list[Any]


class _Transform(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: Annotated[str, Field(pattern=ID_PATTERN)]
    display_name: ShortText = ""
    description: Annotated[str, Field(max_length=2000)] = ""
    input: Annotated[list[TypeId], Field(min_length=1, max_length=50)]
    outputs: Annotated[list[TypeId], Field(min_length=1, max_length=50)]
    version: Annotated[str, Field(max_length=50)]
    active: StrictBool
    personal_data: StrictBool
    settings: dict[str, Any] = Field(default_factory=dict)
    timeout: StrictInt | StrictFloat = DEFAULT_TIMEOUT


def _setting(name: str, decl: Any) -> dict[str, Any]:
    if not isinstance(decl, dict):
        raise ValueError(f"setting {name}: debe ser un objeto")
    raw_kind = decl.get("type")
    kind = SETTING_ALIASES.get(raw_kind, raw_kind) if isinstance(raw_kind, str) else None
    if kind not in SETTING_TYPES:
        raise ValueError(f"setting {name}: type debe ser string, int, float o bool")
    if decl.get("admin_only"):
        raise ValueError(f"setting {name}: admin_only no existe en el protocolo")
    out: dict[str, Any] = {"type": kind}
    if "default" in decl:
        default = decl["default"]
        bad_bool = isinstance(default, bool) and kind != "boolean"
        if not isinstance(default, SETTING_TYPES[kind]) or bad_bool:
            raise ValueError(f"setting {name}: el valor por defecto no es {kind}")
        if isinstance(default, str) and len(default) > 1000:
            raise ValueError(f"setting {name}: el valor por defecto es demasiado largo")
        out["default"] = default
    for key in ("label", "description"):
        if isinstance(decl.get(key), str):
            out[key] = decl[key][:500]
    return out


def normalize_transform(raw: Any, catalog: Container[str]) -> dict[str, Any]:
    """Un transform normalizado o ValueError con el motivo."""
    try:
        t = _Transform.model_validate(raw)
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in e["loc"]) or "?" for e in exc.errors()})
        raise ValueError(f"campos inválidos o ausentes: {', '.join(fields)}") from None
    if not SEMVER_RE.match(t.version):
        raise ValueError(f"version {t.version!r} no es semver (x.y.z)")
    if not 0 < float(t.timeout) <= MAX_TIMEOUT:
        raise ValueError(f"timeout debe estar entre 0 y {MAX_TIMEOUT:g} s")
    unknown = [x for x in (*t.input, *t.outputs) if not TYPE_RE.match(x) or x not in catalog]
    if unknown:
        raise ValueError(f"tipos desconocidos: {', '.join(sorted(set(unknown))[:10])}")
    if len(t.settings) > MAX_SETTINGS:
        raise ValueError(f"más de {MAX_SETTINGS} settings")
    settings = {}
    for name, decl in t.settings.items():
        if not name or len(name) > 64:
            raise ValueError("nombre de setting inválido")
        settings[name] = _setting(name, decl)
    return {
        "id": t.id,
        "display_name": t.display_name or t.id,
        "description": t.description,
        "input": list(dict.fromkeys(t.input)),
        "outputs": list(dict.fromkeys(t.outputs)),
        "version": t.version,
        "active": t.active,
        "personal_data": t.personal_data,
        "settings": settings,
        "timeout": float(t.timeout),
    }


def _label(raw: Any, index: int) -> str:
    tid = raw.get("id") if isinstance(raw, dict) else None
    return repr(tid)[:80] if isinstance(tid, str) else f"#{index + 1}"


def parse_manifest(body: bytes, catalog: Container[str]) -> tuple[dict[str, Any], list[str]]:
    """(manifiesto normalizado, avisos). Lanza `ManifestError` si no vale entero."""
    if len(body) > MAX_MANIFEST_BYTES:
        raise ManifestError("el manifiesto pesa más de 1 MiB")
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise ManifestError("el manifiesto no es JSON válido") from None
    try:
        m = _Manifest.model_validate(data)
    except ValidationError:
        raise ManifestError("el manifiesto no tiene la forma de rastro-remote/1") from None
    if m.protocol != PROTOCOL:
        raise ManifestError(f"protocolo no soportado: {m.protocol[:50]!r} (se espera {PROTOCOL})")
    if len(m.transforms) > MAX_TRANSFORMS:
        raise ManifestError(f"el manifiesto lista más de {MAX_TRANSFORMS} transforms")
    accepted: list[dict[str, Any]] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for i, raw in enumerate(m.transforms):
        try:
            t = normalize_transform(raw, catalog)
        except ValueError as exc:
            warnings.append(f"transform {_label(raw, i)} rechazado: {exc}")
            continue
        if t["id"] in seen:
            warnings.append(f"transform {t['id']!r} rechazado: id repetido")
            continue
        seen.add(t["id"])
        accepted.append(t)
    server = {"name": m.server.name, "version": m.server.version}
    return {"protocol": PROTOCOL, "server": server, "transforms": accepted}, warnings


def warnings_text(warnings: list[str]) -> str | None:
    """Los avisos tal como se guardan en `manifest_error` (None si no hay)."""
    if not warnings:
        return None
    return "\n".join(warnings)[:MAX_WARNINGS_CHARS]
