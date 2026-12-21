"""Comprobar en seco y ejecutar lo que propone el agente (F7; F7-PLAN §1.4).

- `precheck_transform` / `precheck_machine`: todas las comprobaciones de `create_run` o `launch`
  sin gastar nada; devuelven los parámetros congelados y los motivos para pedir aprobación.
- `start_transform` / `start_machine`: crean la ejecución con el contexto de agente
  (`agent_actor` con la solicitud), así que `transform.run` y `machine.run` salen como agente.
  Al aprobar, antes comprueban que lo aprobado sigue siendo lo que se ejecutaría (`request_stale`)
  y aceptan los disclaimers mostrados **fuera** del contexto: los acepta la persona.
- `dispatch`: tras confirmar, encola los jobs o el primer avance de la machine.

Los rechazos llegan como `RequestError` con los códigos de docs/api/F7.md y F7-mcp.md.
"""

import uuid
from dataclasses import dataclass, field
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.context import agent_actor
from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.machines.events import enqueue_advance
from rastro_api.core.machines.launch import LaunchRejected, launch, plan_launch
from rastro_api.core.machines.registry import MachineRegistry
from rastro_api.core.secrets.crypto import load_master_key
from rastro_api.core.transforms import queue
from rastro_api.core.transforms.confirm import agent_reasons, has_user_quota, key_sources
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.remote import with_remotes
from rastro_api.core.transforms.runs import (
    RunOrigin,
    RunRejected,
    accepted_disclaimers,
    check_run,
    create_run,
    disclaimer_hash,
    disclaimer_ok,
    quota_fits,
)
from rastro_api.db.agent_models import AgentRequest, AgentToken
from rastro_api.db.models import Case, Graph, User
from rastro_api.settings import get_settings

# códigos del núcleo → los del contrato de F7 (los demás pasan tal cual)
CODES = {
    "transform_not_found": "not_found",
    "api_key_missing": "api_key_required",
    "unknown_setting": "invalid_setting",
    "admin_only_setting": "invalid_setting",
    "machine_unavailable": "unavailable_machine",
    "machine_changed": "request_stale",
    "disclaimer_required": "request_stale",
}


class RequestError(Exception):
    """Propuesta, aprobación o lectura rechazada. `code` es el del contrato; `info`, sus datos."""

    def __init__(self, status: int, code: str, /, **info: Any) -> None:
        super().__init__(code)
        self.status, self.code, self.info = status, code, info


def _from_run(exc: RunRejected) -> RequestError:
    info: dict[str, Any] = {}
    if exc.code == "quota_exceeded" and ":" in exc.detail:
        info["limit"] = int(exc.detail.rsplit(":", 1)[1])
    if exc.code in ("unknown_setting", "admin_only_setting", "invalid_setting"):
        info["name"] = exc.detail
    return RequestError(exc.status, CODES.get(exc.code, exc.code), **info)


def _from_launch(exc: LaunchRejected) -> RequestError:
    return RequestError(exc.status, CODES.get(exc.code, exc.code), **exc.extra)


@dataclass(frozen=True)
class RunDeps:
    """Lo que hace falta para ejecutar: registros, catálogo y clave maestra (de `app.state`)."""

    transforms: TransformRegistry
    machines: MachineRegistry
    catalog: CatalogService
    master: bytes = field(repr=False)

    @classmethod
    def from_state(cls, state: Any) -> "RunDeps":
        master = load_master_key(get_settings().master_key.get_secret_value())
        return cls(state.transforms, state.machines, state.catalog, master)


@dataclass
class Outcome:
    """La solicitud y lo que hay que encolar tras confirmar (`dispatch`)."""

    request: AgentRequest
    job_ids: list[uuid.UUID] = field(default_factory=list)
    machine_run_id: uuid.UUID | None = None


async def dispatch(pool: Any, outcome: Outcome) -> None:
    """Tras el `commit`: los jobs del transform o el primer avance de la machine."""
    if outcome.job_ids:
        await queue.enqueue(pool, outcome.job_ids)
    if outcome.machine_run_id is not None:
        await enqueue_advance(pool, outcome.machine_run_id, 0)


async def precheck_transform(
    db: AsyncSession,
    redis: Redis,
    deps: RunDeps,
    user: User,
    graph: Graph,
    case: Case,
    *,
    transform_id: str,
    entity_ids: list[str],
    limit: int,
    settings: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Parámetros congelados y motivos de aprobación, o `RequestError`. No gasta ni escribe."""
    registry = await with_remotes(db, deps.transforms)
    spec = registry.get(transform_id)
    if spec is not None and transform_id not in await registry.enabled_ids(db):
        raise RequestError(409, "disabled_transform")
    try:
        checked = await check_run(
            db, registry=registry, master=deps.master, user=user, graph=graph, case=case,
            transform_id=transform_id, entity_ids=entity_ids, limit=limit, settings=settings,
            disclaimer_accepted=False, dry_run=True,
        )  # fmt: skip
        await quota_fits(redis, user, checked)
    except RunRejected as exc:
        raise _from_run(exc) from None
    spec = checked.spec
    optional = {spec.optional_api_key} if spec.optional_api_key else set()
    with_key = await key_sources(db, user.id, optional)
    disclaimer = None
    if spec.disclaimer:
        sha = disclaimer_hash(spec.disclaimer)
        if (spec.id, sha) not in await accepted_disclaimers(db, user):
            disclaimer = {"text": spec.disclaimer, "sha256": sha}
    reasons = agent_reasons(
        spec, with_key, user_quota=has_user_quota(checked.admin),
        disclaimer_pending=disclaimer is not None,
    )  # fmt: skip
    params = {
        "transform_id": spec.id, "version": spec.version, "display_name": spec.display_name,
        "entity_ids": [str(i) for i in checked.ids], "limit": limit, "settings": settings,
        "disclaimer": disclaimer,
    }  # fmt: skip
    return params, reasons


def _name(plan: Any, transform_id: str) -> str:
    spec = plan.transforms.specs.get(transform_id)
    return spec.display_name if spec is not None else transform_id


async def precheck_machine(
    db: AsyncSession,
    deps: RunDeps,
    user: User,
    graph: Graph,
    case: Case,
    *,
    machine_ref: str,
    entity_ids: list[str],
    definition_sha256: str | None = None,
) -> tuple[dict[str, Any], Any]:
    """Parámetros congelados de una machine (con la huella) y el plan de `plan_launch`."""
    try:
        plan = await plan_launch(
            db, machines=deps.machines, transforms=deps.transforms, catalog=deps.catalog,
            user=user, graph=graph, case=case, machine_ref=machine_ref, entity_ids=entity_ids,
            definition_sha256=definition_sha256,
        )  # fmt: skip
    except LaunchRejected as exc:
        raise _from_launch(exc) from None
    params = {
        "machine_ref": machine_ref, "display_name": plan.entry.display_name,
        "definition_sha256": plan.sha, "entity_ids": [str(i) for i in plan.ids],
        "confirm_steps": plan.confirm_steps,
        "transform_names": {s["transform"]: _name(plan, s["transform"])
                            for s in plan.confirm_steps},
        "disclaimers": [{"transform": d["transform"], "text": d["text"],
                         "sha256": disclaimer_hash(d["text"])} for d in plan.disclaimers],
    }  # fmt: skip
    return params, plan


async def start_transform(
    db: AsyncSession,
    redis: Redis,
    deps: RunDeps,
    req: AgentRequest,
    user: User,
    graph: Graph,
    case: Case,
    token: AgentToken,
    *,
    tool: str | None = "run_transform",
    approved_by: str | None = None,
) -> list[uuid.UUID]:
    """Crea la ejecución de una solicitud (auto o aprobada por `approved_by`). Devuelve los jobs."""
    p = req.params
    registry = await with_remotes(db, deps.transforms)
    if approved_by is not None:
        spec = registry.get(p["transform_id"])
        if spec is not None and spec.version != p["version"]:
            raise RequestError(409, "request_stale")
        shown = (p.get("disclaimer") or {}).get("sha256")
        if spec is not None and spec.disclaimer:
            if shown is not None and shown != disclaimer_hash(spec.disclaimer):
                raise RequestError(409, "request_stale")
            if shown is not None:  # lo acepta la persona al aprobar, no el agente
                await disclaimer_ok(db, user, spec, accept=True)
    origin = RunOrigin(agent_request_id=req.id, approved_by=approved_by)
    try:
        with agent_actor(token.id, token.name, tool=tool, request_id=req.id):
            run, jobs = await create_run(
                db, redis, registry=registry, master=deps.master, user=user, graph=graph,
                case=case, transform_id=p["transform_id"], entity_ids=p["entity_ids"],
                limit=p["limit"], settings=p["settings"], disclaimer_accepted=False,
                origin=origin,
            )  # fmt: skip
    except RunRejected as exc:
        raise _from_run(exc) from None
    req.run_id = run.id
    return [j.id for j in jobs]


async def start_machine(
    db: AsyncSession,
    deps: RunDeps,
    req: AgentRequest,
    user: User,
    graph: Graph,
    case: Case,
    token: AgentToken,
    *,
    approved_by: str,
) -> uuid.UUID:
    """Lanza la machine aprobada (`origin = agent`, pasos confirmados). Devuelve su id."""
    p = req.params
    _, plan = await precheck_machine(
        db, deps, user, graph, case, machine_ref=p["machine_ref"], entity_ids=p["entity_ids"],
        definition_sha256=p["definition_sha256"],
    )  # fmt: skip
    shown = {(d["transform"], d["sha256"]) for d in p["disclaimers"]}
    pending = {(d["transform"], disclaimer_hash(d["text"])) for d in plan.disclaimers}
    if plan.confirm_steps != p["confirm_steps"] or not pending <= shown:
        raise RequestError(409, "request_stale")
    for d in plan.disclaimers:  # los acepta la persona al aprobar
        await disclaimer_ok(db, user, plan.transforms.specs[d["transform"]], accept=True)
    extra = {"agent_request_id": str(req.id), "approved_by": approved_by}
    try:
        with agent_actor(token.id, token.name, tool="run_machine", request_id=req.id):
            run = await launch(
                db, machines=deps.machines, transforms=deps.transforms, catalog=deps.catalog,
                user=user, graph=graph, case=case, machine_ref=p["machine_ref"],
                entity_ids=p["entity_ids"], confirm=True, disclaimers_accepted=True,
                origin="agent", definition_sha256=p["definition_sha256"], audit_extra=extra,
            )  # fmt: skip
    except LaunchRejected as exc:
        raise _from_launch(exc) from None
    req.machine_run_id = run.id
    return run.id
