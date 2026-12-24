"""Lo demás que guarda datos de un caso purgado (F8-03), además del grafo y su registro.

- Importaciones (`import_jobs`: el fichero subido, su mapeo y su resumen) e informes
  (`report_jobs`: la imagen y el PDF/DOCX generados) de los grafos del caso: se borran. Los
  ficheros viven en la BD; no hay copias en disco (las exportaciones se generan al vuelo).
- Preferencias por usuario de esos grafos (`graph_prefs`: filtros con texto buscado, vistas):
  se borran.
- Trabajos de transform (`transform_jobs.error`): el texto del error de un transform puede llevar
  el valor de entrada (un teléfono, un correo) o lo que el servidor remoto devuelva; se sustituye
  por `[redacted]` y se conserva el código del error. Los ajustes de cada ejecución
  (`transform_runs.settings`, que pueden llevar texto del analista) se vacían.
- Propuestas del agente del caso: las pendientes se cancelan y el texto libre del agente
  (`reason_text`) se vacía en todas.
"""

import uuid
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.agent_models import AgentRequest
from rastro_api.db.graph_models import GraphPrefs
from rastro_api.db.import_models import ImportJob
from rastro_api.db.report_models import ReportJob
from rastro_api.db.transform_models import TransformJob, TransformRun


def _rowcount(res: Any) -> int:
    return int(getattr(res, "rowcount", 0) or 0)


async def purge_case_extra(
    db: AsyncSession, case_id: uuid.UUID, gids: list[uuid.UUID]
) -> dict[str, int]:
    out = {"imports": 0, "reports": 0, "prefs": 0, "agent_requests": 0, "job_errors": 0}
    runs = select(TransformRun.id).where(TransformRun.case_id == case_id)
    res = await db.execute(
        update(TransformJob)
        .where(TransformJob.run_id.in_(runs), TransformJob.error.is_not(None))
        .values(error="[redacted]")
    )
    out["job_errors"] = _rowcount(res)
    await db.execute(
        update(TransformRun).where(TransformRun.case_id == case_id).values(settings={})
    )
    if gids:
        for key, model in (("imports", ImportJob), ("reports", ReportJob), ("prefs", GraphPrefs)):
            out[key] = _rowcount(await db.execute(delete(model).where(model.graph_id.in_(gids))))
    await db.execute(
        update(AgentRequest).where(AgentRequest.case_id == case_id).values(reason_text=None)
    )
    res = await db.execute(
        update(AgentRequest)
        .where(AgentRequest.case_id == case_id, AgentRequest.status == "pending")
        .values(status="cancelled")
    )
    out["agent_requests"] = _rowcount(res)
    return out
