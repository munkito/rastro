"""Dependencia FastAPI del catálogo."""

from typing import Annotated

from fastapi import Depends, Request

from rastro_api.core.catalog.service import CatalogService


def get_catalog(request: Request) -> CatalogService:
    service: CatalogService = request.app.state.catalog
    return service


CatalogDep = Annotated[CatalogService, Depends(get_catalog)]
