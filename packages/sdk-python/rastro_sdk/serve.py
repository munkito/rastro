"""Servidor del protocolo `rastro-remote/1` con los transforms de un paquete (F6 · E3).

`create_app(carpeta, token)` devuelve una aplicación ASGI (Starlette).
Contrato: docs/api/remotos.md.
El id del manifiesto es la parte local del id del transform (tras el último punto) y tiene que
cumplir `^[a-z0-9_]{1,64}$`; si no, el servidor se niega a arrancar.
"""

import asyncio
import hmac
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from starlette.applications import Starlette
from starlette.requests import ClientDisconnect, Request
from starlette.responses import Response
from starlette.routing import Route

from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import load_manifest
from rastro_sdk.results import InEntity
from rastro_sdk.serve_context import MIN_TOKEN_CHARS, ServeContext, make_http_client
from rastro_sdk.transform import TransformSpec
from rastro_sdk.transforms_loader import load_transforms

PROTOCOL = "rastro-remote/1"
MAX_BODY = 1024 * 1024
MAX_TIMEOUT = 60.0
MAX_TRANSFORMS = 200
MAX_LIMIT = 10_000
MAX_ERROR_CHARS = 500
ID_RE = re.compile(r"^[a-z0-9_]{1,64}$")
# Nombres de tipo de ajuste del protocolo (docs/api/remotos.md) frente a los del `@transform`.
WIRE_TYPES = {"string": "string", "integer": "int", "number": "float", "boolean": "bool"}
PYTHON_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
}


class ServeError(Exception):
    """El paquete o el token no permiten arrancar el servidor."""


def remote_id(spec: TransformSpec) -> str:
    return spec.id.rsplit(".", 1)[-1]


def _json(status: int, payload: dict[str, Any]) -> Response:
    return Response(json.dumps(payload), status_code=status, media_type="application/json")


def _error(status: int, text: str) -> Response:
    return _json(status, {"error": text[:MAX_ERROR_CHARS]})


def _load_specs(package_dir: Path) -> tuple[str, str, dict[str, TransformSpec]]:
    try:
        pkg = load_manifest(package_dir)
        specs = load_transforms(pkg)
    except CatalogError as exc:
        raise ServeError("; ".join(exc.problems)) from exc
    if not specs:
        raise ServeError(f"{pkg.id}: el paquete no declara ningún transform")
    if len(specs) > MAX_TRANSFORMS:
        raise ServeError(f"{pkg.id}: {len(specs)} transforms (máximo {MAX_TRANSFORMS})")
    by_id: dict[str, TransformSpec] = {}
    for spec in specs:
        rid = remote_id(spec)
        if not ID_RE.fullmatch(rid):
            raise ServeError(f"{spec.id}: el id remoto {rid!r} no cumple ^[a-z0-9_]{{1,64}}$")
        if rid in by_id:
            raise ServeError(f"{spec.id}: el id remoto {rid!r} ya lo usa {by_id[rid].id}")
        by_id[rid] = spec
    return pkg.id, pkg.version, by_id


def _timeout(spec: TransformSpec) -> float:
    return min(spec.timeout, MAX_TIMEOUT)


def _manifest_entry(rid: str, spec: TransformSpec) -> dict[str, Any]:
    settings = {}
    for key, decl in spec.settings.items():
        entry: dict[str, Any] = {"type": WIRE_TYPES[decl["type"]]}
        if "default" in decl:
            entry["default"] = decl["default"]
        settings[key] = entry
    return {
        "id": rid,
        "display_name": spec.display_name,
        "description": spec.description,
        "input": list(spec.inputs),
        "outputs": list(spec.outputs),
        "version": spec.version,
        "active": spec.active,
        "personal_data": spec.personal_data,
        "settings": settings,
        "timeout": _timeout(spec),
    }


def _settings_problem(spec: TransformSpec, given: object) -> str | None:
    if not isinstance(given, dict):
        return "settings debe ser un objeto"
    for key, value in given.items():
        decl = spec.settings.get(key)
        if decl is None:
            return f"ajuste desconocido: {key}"
        kinds = PYTHON_TYPES[decl["type"]]
        if not isinstance(value, kinds) or (isinstance(value, bool) and kinds != (bool,)):
            return f"el ajuste {key} debe ser de tipo {WIRE_TYPES[decl['type']]}"
    return None


def _entity_problem(spec: TransformSpec, entity: object) -> str | None:
    if not isinstance(entity, dict):
        return "entity debe ser un objeto"
    if not isinstance(entity.get("type"), str) or not isinstance(entity.get("value"), str):
        return "entity.type y entity.value deben ser texto"
    if not isinstance(entity.get("properties", {}), dict):
        return "entity.properties debe ser un objeto"
    if entity["type"] not in spec.inputs:
        return f"el transform no admite entradas de tipo {entity['type']}"
    return None


def _limit_problem(limit: object) -> str | None:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        return f"limit debe ser un entero entre 1 y {MAX_LIMIT}"
    return None


def _validate(spec: TransformSpec, body: object) -> str | None:
    if not isinstance(body, dict):
        return "el cuerpo debe ser un objeto JSON"
    if "case_id_hash" in body and not isinstance(body["case_id_hash"], str):
        return "case_id_hash debe ser texto"
    return (
        _entity_problem(spec, body.get("entity"))
        or _settings_problem(spec, body.get("settings", {}))
        or _limit_problem(body.get("limit"))
    )


async def _read_body(request: Request) -> bytes | None:
    """El cuerpo, o `None` si pasa de 1 MiB (se corta la lectura sin guardarlo entero)."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY:
        return None
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


async def _execute(spec: TransformSpec, body: dict[str, Any], http: httpx.AsyncClient) -> Response:
    raw = body["entity"]
    entity = InEntity(
        type_id=raw["type"], value=raw["value"], properties=dict(raw.get("properties", {}))
    )
    limit: int = body["limit"]
    ctx = ServeContext(
        limit=limit, settings={**spec.settings_defaults(), **body.get("settings", {})}, http=http
    )
    try:
        async with asyncio.timeout(_timeout(spec)) as scope:
            results = await spec.func(entity, ctx)
    except TimeoutError:
        if scope.expired():
            return _error(504, f"TimeoutError: el transform superó {_timeout(spec):g} s")
        return _error(500, "TimeoutError: el transform agotó un plazo interno")
    except Exception as exc:  # el texto va al job; el traceback nunca sale del servidor
        return _error(500, f"{type(exc).__name__}: {exc}")
    kept = list(results)[:limit]
    if len(results) > limit:
        ctx.log("warning", f"{len(results)} resultados; se devuelven los primeros {limit}")
    entities = [
        {
            "type": e.type_id,
            "value": e.value,
            "properties": e.properties,
            "link_label": e.link_label,
        }
        for e in kept
    ]
    try:
        return _json(200, {"entities": entities, "messages": ctx.messages})
    except (TypeError, ValueError) as exc:
        return _error(500, f"{type(exc).__name__}: respuesta no serializable ({exc})")


def create_app(package_dir: Path | str, token: str) -> Starlette:
    """Aplicación ASGI del protocolo para el paquete. Lanza `ServeError` si no puede servirlo."""
    if len(token) < MIN_TOKEN_CHARS:
        raise ServeError(f"el token debe tener al menos {MIN_TOKEN_CHARS} caracteres")
    server_name, server_version, specs = _load_specs(Path(package_dir))
    manifest = {
        "protocol": PROTOCOL,
        "server": {"name": server_name, "version": server_version},
        "transforms": [_manifest_entry(rid, spec) for rid, spec in specs.items()],
    }
    expected = token.encode()
    http = make_http_client()

    def authorized(request: Request) -> bool:
        scheme, _, given = request.headers.get("authorization", "").partition(" ")
        return scheme.lower() == "bearer" and hmac.compare_digest(given.encode(), expected)

    async def get_manifest(request: Request) -> Response:
        if not authorized(request):
            return _error(401, "token ausente o inválido")
        return _json(200, manifest)

    async def run(request: Request) -> Response:
        if not authorized(request):
            return _error(401, "token ausente o inválido")
        spec = specs.get(request.path_params["id"])
        if spec is None:
            return _error(404, "transform desconocido")
        try:
            data = await _read_body(request)
        except ClientDisconnect:
            return _error(400, "petición interrumpida")
        if data is None:
            return _error(413, "el cuerpo pasa de 1 MiB")
        try:
            body = json.loads(data)
        except (ValueError, RecursionError):
            return _error(422, "el cuerpo no es JSON válido")
        problem = _validate(spec, body)
        if problem:
            return _error(422, problem)
        resp = await _execute(spec, body, http)
        raw = bytes(resp.body)
        if resp.status_code >= 500 and token.encode() in raw:
            # El texto de una excepción del transform podría llevar el token: nunca sale.
            text = str(json.loads(raw).get("error", "")).replace(token, "[token]")
            return _error(resp.status_code, text)
        return resp

    @asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        yield
        await http.aclose()

    app = Starlette(
        routes=[Route("/manifest", get_manifest), Route("/run/{id}", run, methods=["POST"])],
        lifespan=lifespan,
    )
    app.router.redirect_slashes = False  # sin 307 antes de autenticar: lo desconocido es 404
    return app
