"""Middleware: CSRF por cabecera, límite de cuerpo, cabeceras de seguridad y métricas."""

import re
import time
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import Counter, Histogram

from rastro_api.core.graph.model import OPS_MAX_BODY_BYTES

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
BODY_LIMITS = ((re.compile(r"^/api/graphs/[^/]+/ops$"), OPS_MAX_BODY_BYTES),)


def body_limit(path: str, default: int) -> int:
    return next((limit for rx, limit in BODY_LIMITS if rx.match(path)), default)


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
