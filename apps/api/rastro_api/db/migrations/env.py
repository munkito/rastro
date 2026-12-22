"""Entorno de Alembic (async). La URL sale de DATABASE_URL."""

import asyncio
import os

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from rastro_api.db import (  # noqa: F401  (registran las tablas)
    agent_models,
    dataset_models,
    graph_models,
    import_models,
    machine_models,
    models,
    notification_models,
    package_models,
    remote_models,
    report_models,
    transform_models,
)
from rastro_api.db.base import Base

target_metadata = Base.metadata


def _run(connection) -> None:  # type: ignore[no-untyped-def]
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        include_object=_include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


# Índices de expresión creados a mano en una migración y que el modelo no declara.
_MANUAL_INDEXES = {"ix_graph_ops_restorable"}


def _include_object(
    obj: object, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    return not (type_ == "index" and name in _MANUAL_INDEXES)


async def _main() -> None:
    engine = create_async_engine(os.environ["DATABASE_URL"])
    async with engine.connect() as conn:
        await conn.run_sync(_run)
    await engine.dispose()


asyncio.run(_main())
