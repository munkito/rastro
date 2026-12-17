"""Servicio de catálogo de tipos de entidad: carga los paquetes de `plugins/*` al arrancar."""

from rastro_api.core.catalog.deps import CatalogDep, get_catalog
from rastro_api.core.catalog.service import (
    CatalogService,
    default_plugins_dir,
    load_catalog_service,
)

__all__ = [
    "CatalogDep",
    "CatalogService",
    "default_plugins_dir",
    "get_catalog",
    "load_catalog_service",
]
