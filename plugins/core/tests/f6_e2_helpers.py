"""Utilidades comunes de las pruebas adversariales de F6 · E2 (sin lógica de prueba)."""

from __future__ import annotations

from typing import Any

import httpx
import respx
from core_tests_helpers import spec

from rastro_sdk import InEntity, OutEntity
from rastro_sdk.testing import FakeContext

PAGE = "core.web.page"
CONTACTS = "core.web.contacts"
MIB = 1024 * 1024


async def invoke(
    tid: str, type_id: str, value: str, *, limit: int = 50
) -> tuple[list[OutEntity], FakeContext, BaseException | None]:
    """Ejecuta el transform y devuelve (resultados, contexto, excepción) sin perder el contexto."""
    s = spec(tid)
    async with httpx.AsyncClient(follow_redirects=True) as http:
        ctx = FakeContext(limit=limit, settings=s.settings_defaults(), http=http)
        try:
            out = await s.func(InEntity(type_id, value, {}, "e1"), ctx)
        except Exception as exc:
            return [], ctx, exc
    return list(out), ctx, None


def flat(obj: Any) -> list[Any]:
    """Aplana valores anidados de las propiedades."""
    if isinstance(obj, dict):
        return [x for v in obj.values() for x in flat(v)]
    if isinstance(obj, list | tuple | set):
        return [x for v in obj for x in flat(v)]
    return [obj]


def values_of(out: list[OutEntity], type_id: str) -> list[str]:
    return [o.value for o in out if o.type_id == type_id]


def html(body: str, head: str = "") -> str:
    return f"<!doctype html><html><head>{head}</head><body>{body}</body></html>"


def site(
    page: str | bytes,
    *,
    robots: str | bytes | None = None,
    host: str = "example.com",
    ctype: str = "text/html; charset=utf-8",
    headers: dict[str, str] | None = None,
    status: int = 200,
) -> tuple[respx.Route, respx.Route]:
    """Monta robots.txt y la portada de un host (http y https). Lo no mapeado da 404."""
    rob = respx.route(host=host, path="/robots.txt").mock(
        return_value=httpx.Response(200, content=robots)
        if robots is not None
        else httpx.Response(404)
    )
    pg = respx.route(host=host, path="/").mock(
        return_value=httpx.Response(
            status, content=page, headers={"content-type": ctype, **(headers or {})}
        )
    )
    respx.route().mock(return_value=httpx.Response(404))
    return rob, pg


def warned(ctx: FakeContext) -> bool:
    """Hay algún aviso (se acepta `warn` aquí; el nivel válido se comprueba aparte)."""
    return any(level in ("warning", "warn") for level, _ in ctx.logs)


def truncation_noted(ctx: FakeContext) -> bool:
    return any("2 MiB" in msg for _, msg in ctx.logs)
