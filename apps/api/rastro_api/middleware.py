"""Middleware: CSRF por cabecera, límite de cuerpo, cabeceras de seguridad y métricas."""

import re
import time
from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import Counter, Histogram
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from rastro_api.core.graph.model import OPS_MAX_BODY_BYTES
from rastro_api.core.jsonlimits import MAX_BODY_DEPTH, TOO_DEEP_DETAIL, DepthScanner, TooDeep
from rastro_api.core.reports.image import REPORT_MAX_BODY_BYTES
from rastro_api.schemas_prefs import PREFS_MAX_BYTES

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
CSRF_HEADER = "x-rastro-csrf"

REQUESTS = Counter("rastro_http_requests_total", "Peticiones HTTP", ["method", "route", "status"])
LATENCY = Histogram("rastro_http_request_seconds", "Latencia HTTP", ["method", "route"])

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

Next = Callable[[Request], Awaitable[Response]]

# Rutas con un límite de cuerpo propio (la ruta vuelve a contar los bytes al leer el cuerpo).
BODY_LIMITS = (
    (re.compile(r"/api/graphs/[^/]+/ops"), OPS_MAX_BODY_BYTES),
    (re.compile(r"/api/graphs/[^/]+/prefs"), 2 * PREFS_MAX_BYTES),
    # la ruta corta al leer con el tope de la configuración (RASTRO_IMPORT_MAX_BYTES)
    (re.compile(r"/api/graphs/[^/]+/imports"), 1 << 40),
    # paquete instalable (F6 · E5): la ruta corta al leer con RASTRO_PACKAGE_MAX_BYTES
    (re.compile(r"/api/admin/packages"), 1 << 40),
    # el informe lleva la imagen del grafo en base64 (20 MiB como mucho, F4b-06)
    (re.compile(r"/api/graphs/[^/]+/reports"), REPORT_MAX_BODY_BYTES),
)


def body_limit(path: str, default: int) -> int:
    return next((limit for rx, limit in BODY_LIMITS if rx.fullmatch(path)), default)


def make_middleware(max_body: int) -> Callable[[Request, Next], Awaitable[Response]]:
    async def middleware(request: Request, call_next: Next) -> Response:
        start = time.perf_counter()
        if request.method in UNSAFE and request.url.path.startswith("/api/"):
            if request.headers.get(CSRF_HEADER) != "1":
                return _finish(request, JSONResponse({"detail": "csrf"}, 403), start)
            length = request.headers.get("content-length")
            limit = body_limit(request.url.path, max_body)
            if length and (not length.isdigit() or int(length) > limit):
                return _finish(request, JSONResponse({"detail": "body_too_large"}, 413), start)
        response = await call_next(request)
        return _finish(request, response, start)

    return middleware


def _finish(request: Request, response: Response, start: float) -> Response:
    route = request.scope.get("route")
    path = getattr(route, "path", "unmatched")
    REQUESTS.labels(request.method, path, str(response.status_code)).inc()
    LATENCY.labels(request.method, path).observe(time.perf_counter() - start)
    for key, value in SECURITY_HEADERS.items():
        response.headers.setdefault(key, value)
    return response


def json_too_deep() -> HTTPException:
    """422 `json_too_deep` (con la misma forma que los demás 422 de validación)."""
    return HTTPException(422, TOO_DEEP_DETAIL)


class JsonDepthLimit:
    """Rechaza con 422 `json_too_deep` los cuerpos con más de `MAX_BODY_DEPTH` niveles.

    Envuelve `receive` y revisa cada trozo del cuerpo al llegar, antes de que nadie lo decodifique
    (el decodificador de Python es recursivo y un cuerpo muy anidado lo tumbaría con un 500).
    Vale para todas las rutas: las que decodifican FastAPI y las que leen el cuerpo a mano.
    Se lanza como `HTTPException`, que FastAPI deja pasar tal cual al leer el cuerpo.
    """

    def __init__(self, app: ASGIApp, limit: int = MAX_BODY_DEPTH) -> None:
        self.app = app
        self.limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in UNSAFE or _is_multipart(scope):
            await self.app(scope, receive, send)
            return
        scanner = DepthScanner(self.limit)

        async def checked_receive() -> Message:
            message = await receive()
            if message["type"] == "http.request":
                try:
                    scanner.feed(message.get("body", b""))
                except TooDeep:
                    raise json_too_deep() from None
            return message

        await self.app(scope, checked_receive, send)


def _is_multipart(scope: Scope) -> bool:
    for name, value in scope.get("headers", ()):
        if name == b"content-type":
            return bool(value.lower().startswith(b"multipart/"))
    return False
