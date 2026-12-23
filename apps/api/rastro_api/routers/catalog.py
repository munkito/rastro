"""Catálogo de tipos de entidad e iconos (solo lectura)."""

import re
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.catalog import CatalogDep
from rastro_api.core.catalog.entity_details import entity_details
from rastro_api.core.transforms.registry import TransformRegistry

router = APIRouter(prefix="/api/catalog", tags=["catalog"])

# Un SVG nunca se interpreta como página: sin scripts, sin recursos externos, sin sniffing.
SVG_HEADERS = {
    "Cache-Control": "public, max-age=86400",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    "X-Content-Type-Options": "nosniff",
}
_TAG = re.compile(r'(?:W/)?"[^"]*"')  # con fullmatch


def _etag_matches(header: str | None, etag: str) -> bool:
    if not header:
        return False
    if header.strip() == "*":
        return True
    wanted = etag.removeprefix("W/")
    return any(
        _TAG.fullmatch(tag) is not None and tag.removeprefix("W/") == wanted
        for tag in (t.strip() for t in header.split(","))
    )


@router.get("/entity-types")
async def entity_types(request: Request, _: CurrentUser, catalog: CatalogDep) -> Response:
    headers = {"ETag": catalog.etag, "Cache-Control": "private, no-cache"}
    if _etag_matches(request.headers.get("if-none-match"), catalog.etag):
        return Response(status_code=304, headers=headers)
    return Response(catalog.payload, media_type="application/json", headers=headers)


@router.get("/entity-details")
async def entity_details_by_type(
    request: Request, _: CurrentUser, db: DB, catalog: CatalogDep
) -> dict[str, list[dict[str, Any]]]:
    """Datos del panel de detalle por tipo, con los heredados (F6c, ADR 0018)."""
    registry: TransformRegistry = request.app.state.transforms
    return await entity_details(db, catalog, registry)


@router.get("/icons/{type_id}.svg")
async def entity_icon(type_id: str, _: CurrentUser, catalog: CatalogDep) -> Response:
    svg = catalog.icon_svg(type_id)
    if svg is None:
        raise HTTPException(404, "type_not_found")
    return Response(svg, media_type="image/svg+xml", headers=SVG_HEADERS)
