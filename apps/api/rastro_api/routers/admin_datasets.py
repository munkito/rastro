"""Administración de los conjuntos de datos (F6b-1 D2, ADR 0015; docs/api/F6b-1.md §2). Solo
`admin`; las que escriben piden CSRF.

La lógica y la auditoría están en `core/datasets/admin.py`; aquí solo se traduce a HTTP.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from rastro_api.core.auth.deps import DB, require_roles
from rastro_api.core.datasets.admin import AdminError, DatasetAdmin
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.db.models import User
from rastro_api.settings import get_settings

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


def _service(request: Request, db: Any) -> DatasetAdmin:
    registry: DatasetRegistry = request.app.state.datasets
    s = get_settings()
    return DatasetAdmin(db, registry, datasets_on=s.datasets_enabled, contact_email=s.contact_email)


def _error(exc: AdminError) -> JSONResponse:
    return JSONResponse(exc.body(), status_code=exc.status)


@router.get("")
async def list_datasets(request: Request, _: Admin, db: DB) -> Any:
    transforms = request.app.state.transforms
    packages_on = {p: on for p, on in (await _packages_on(db, transforms)).items()}
    out = await _service(request, db).list(transforms.package_info, packages_on)
    out["contact_email"]["invalid"] = get_settings().contact_email_invalid
    await db.commit()
    return out


async def _packages_on(db: Any, transforms: Any) -> dict[str, bool]:
    from sqlalchemy import select

    from rastro_api.db.transform_models import PackageState

    rows = dict((await db.execute(select(PackageState.id, PackageState.enabled))).all())
    return {p: bool(rows.get(p, d)) for p, d in transforms.package_defaults.items()}


@router.get("/{dataset_id}")
async def get_dataset(dataset_id: DatasetId, request: Request, _: Admin, db: DB) -> Any:
    try:
        return await _service(request, db).get(dataset_id)
    except AdminError as exc:
        return _error(exc)


@router.post("/{dataset_id}/refresh", status_code=202)
async def refresh_dataset(dataset_id: DatasetId, request: Request, user: Admin, db: DB) -> Any:
    try:
        await _service(request, db).refresh(
            dataset_id, user, request.app.state.redis, request.app.state.arq
        )
    except AdminError as exc:
        return _error(exc)
    return {"queued": True}


@router.post("/{dataset_id}/clear")
async def clear_dataset(dataset_id: DatasetId, request: Request, user: Admin, db: DB) -> Any:
    try:
        return {"cleared": await _service(request, db).clear(dataset_id, user)}
    except AdminError as exc:
        return _error(exc)


@router.patch("/{dataset_id}")
async def patch_dataset(
    dataset_id: DatasetId, body: DatasetPatch, request: Request, user: Admin, db: DB
) -> Any:
    try:
        return await _service(request, db).patch(dataset_id, user, body.enabled, body.settings)
    except AdminError as exc:
        return _error(exc)
