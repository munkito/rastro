"""Administración de los conjuntos de datos (F6b-1 D2, ADR 0015; docs/api/F6b-1.md §2). Solo
`admin`; las que escriben piden CSRF.

Reservado por E1a: montado en la API con las rutas del contrato, que responden
`501 not_implemented` hasta que E1b ponga la lógica (`core/datasets/admin.py`) y la auditoría.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from rastro_api.core.auth.deps import require_roles
from rastro_api.db.models import User

router = APIRouter(prefix="/api/admin/datasets", tags=["admin"])
Admin = Annotated[User, Depends(require_roles("admin"))]
DatasetId = Annotated[
    str, Path(pattern=r"^[a-z][a-z0-9_]{0,31}\.[a-z][a-z0-9_]{0,31}$", max_length=65)
]


class DatasetPatch(BaseModel):
    """`PATCH`: lo que no viene no cambia. `settings` sustituye solo las claves que trae."""

    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool | None = None
    settings: dict[str, Any] | None = Field(default=None, max_length=20)


def _pending() -> JSONResponse:
    return JSONResponse({"detail": "not_implemented"}, status_code=501)


@router.get("")
async def list_datasets(_: Admin) -> Any:
    return _pending()


@router.get("/{dataset_id}")
async def get_dataset(dataset_id: DatasetId, _: Admin) -> Any:
    return _pending()


@router.post("/{dataset_id}/refresh")
async def refresh_dataset(dataset_id: DatasetId, _: Admin) -> Any:
    return _pending()


@router.post("/{dataset_id}/clear")
async def clear_dataset(dataset_id: DatasetId, _: Admin) -> Any:
    return _pending()


@router.patch("/{dataset_id}")
async def patch_dataset(dataset_id: DatasetId, body: DatasetPatch, _: Admin) -> Any:
    return _pending()
