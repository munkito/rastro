"""Validar una machine contra el catálogo y los transforms en uso (F5-02, F5-06, F5-11).

La forma la da `load_machine` y la semántica `validate_machine`, los dos del SDK: los mismos que
usan `rastro-sdk verify` y la instalación de paquetes. Aquí se les da el catálogo y los transforms
de este momento (locales y remotos, con si están habilitados) y se calcula lo que la API
devuelve: disponibilidad, pasos que piden confirmación y disclaimers.

E4 también lo usa al lanzar: `available` (409 `machine_unavailable`), `confirm_steps`
(confirmación implícita), `disclaimers` (428) y `freeze`/`thaw` (definición congelada).
"""

import hashlib
import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.transforms.confirm import key_sources as key_sources
from rastro_api.core.transforms.confirm import step_reasons
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.remote import with_remotes
from rastro_api.core.transforms.runs import disclaimer_hash
from rastro_sdk import TransformSpec
from rastro_sdk.machines.load import machine_from_data
from rastro_sdk.machines.model import (
    MachineDef,
    ParallelStep,
    Problem,
    RunStep,
    TransformInfo,
    blocking,
)
from rastro_sdk.machines.validate import validate_machine

# la regla vive en core/transforms/confirm.py (la comparten F5 y F7); se reexporta
confirm_reasons = step_reasons

# problemas que hacen que un transform «falte» para lanzar (`unavailable`)
MISSING_CODES = ("unknown_transform", "disabled_transform")


@dataclass(frozen=True)
class Transforms:
    """Los transforms en uso: el `TransformInfo` que pide el validador y la especificación."""

    infos: Mapping[str, TransformInfo]
    specs: Mapping[str, TransformSpec]


async def current_transforms(db: AsyncSession, registry: TransformRegistry) -> Transforms:
    """Locales y remotos activos, cada uno con `enabled` según la administración."""
    reg = await with_remotes(db, registry)
    enabled = await reg.enabled_ids(db)
    specs = {s.id: s for s in reg.all()}
    infos = {tid: TransformInfo.from_spec(s, enabled=tid in enabled) for tid, s in specs.items()}
    return Transforms(infos, specs)


@dataclass(frozen=True)
class Check:
    problems: list[Problem]

    @property
    def valid(self) -> bool:
        """Se puede guardar o instalar: ningún problema bloqueante."""
        return not blocking(self.problems)

    @property
    def available(self) -> bool:
        """Se puede lanzar: ningún problema, ni siquiera un transform deshabilitado."""
        return not self.problems

    def unavailable(self, defn: MachineDef | None) -> list[dict[str, str]]:
        """Los transforms que faltan, con su código (`unknown_transform`, `disabled_transform`)."""
        out: dict[str, str] = {}
        refs = dict(run_steps(defn)) if defn is not None else {}
        for p in self.problems:
            if p.code not in MISSING_CODES:
                continue
            base = p.path.rsplit("/", 1)[0]
            step = refs.get(base)
            tid = step.transform if step is not None else _trigger_transform(defn, base)
            if tid is not None:
                out.setdefault(tid, p.code)
        return [{"transform": t, "code": c} for t, c in out.items()]


def _trigger_transform(defn: MachineDef | None, base: str) -> str | None:
    if defn is None or not base.startswith("triggers/"):
        return None
    try:
        return defn.triggers[int(base.split("/")[1])].run
    except (ValueError, IndexError):
        return None


def json_problems(defn: MachineDef) -> list[Problem]:
    """El documento debe caber en JSON (se guarda en JSONB y se congela al lanzar)."""
    try:
        json.dumps(defn.raw, allow_nan=False)
    except (TypeError, ValueError):
        return [Problem("", 1, 1, "invalid_value", "tiene un valor que no cabe en JSON")]
    return []


# Fuentes que solo se consultan a mano (F6b-1 D1): su política de uso prohíbe lo periódico y lo
# masivo, así que una machine programada o con triggers no puede llamarlas. `<paquete>.<fuente>`.
ON_DEMAND_ONLY = frozenset({"geo.nominatim"})


def _on_demand_source(spec: TransformSpec | None) -> str | None:
    if spec is None or spec.source_id is None:
        return None
    source = f"{spec.id.split('.', 1)[0]}.{spec.source_id}"
    return source if source in ON_DEMAND_ONLY else None


def on_demand_problems(defn: MachineDef, transforms: Transforms) -> list[Problem]:
    """`source_on_demand_only`: transforms de fuentes solo bajo demanda en una programación (los
    pasos) o en un trigger (su `run`)."""
    refs: list[tuple[str, str]] = []
    if defn.schedule:
        refs += [(f"{path}/run", step.transform) for path, step in run_steps(defn)]
    refs += [(f"triggers/{i}/run", trig.run) for i, trig in enumerate(defn.triggers)]
    out = []
    for path, tid in refs:
        source = _on_demand_source(transforms.specs.get(tid))
        if source is not None:
            line, col = defn.where(path)
            where = "una programación" if path.startswith("steps") else "un trigger"
            out.append(
                Problem(
                    path,
                    line,
                    col,
                    "source_on_demand_only",
                    f"«{tid}» usa {source}, que solo admite consultas puntuales a mano: "
                    f"no puede ir en {where}",
                )
            )
    return out


def check(defn: MachineDef, catalog: CatalogService, transforms: Transforms) -> Check:
    problems = (
        json_problems(defn)
        + validate_machine(defn, catalog.catalog, transforms.infos)
        + on_demand_problems(defn, transforms)
    )
    return Check(sorted(problems, key=lambda p: (p.line, p.col, p.path, p.code)))


def run_steps(defn: MachineDef) -> Iterator[tuple[str, RunStep]]:
    """Cada `run`, también las ramas de `parallel`, con su ruta en el YAML."""
    for i, step in enumerate(defn.steps):
        if isinstance(step, RunStep):
            yield f"steps/{i}", step
        elif isinstance(step, ParallelStep):
            for j, branch in enumerate(step.branches):
                yield f"steps/{i}/parallel/{j}", branch


def optional_sources(defn: MachineDef, transforms: Transforms) -> set[str]:
    out = set()
    for _, step in run_steps(defn):
        spec = transforms.specs.get(step.transform)
        if spec is not None and spec.optional_api_key:
            out.add(spec.optional_api_key)
    return out


def confirm_steps(
    defn: MachineDef, transforms: Transforms, with_key: set[str]
) -> list[dict[str, Any]]:
    """Los pasos ante los que la ejecución se para con una pregunta implícita."""
    out = []
    for path, step in run_steps(defn):
        spec = transforms.specs.get(step.transform)
        reasons = confirm_reasons(spec, with_key) if spec is not None else []
        if reasons:
            out.append({"path": path, "transform": step.transform, "reasons": reasons})
    return out


def disclaimers(
    defn: MachineDef, transforms: Transforms, accepted: set[tuple[str, str]]
) -> list[dict[str, Any]]:
    """Disclaimers de los transforms de sus pasos, una vez cada uno, y si ya se aceptaron."""
    out: dict[str, dict[str, Any]] = {}
    for _, step in run_steps(defn):
        spec = transforms.specs.get(step.transform)
        if spec is None or not spec.disclaimer or spec.id in out:
            continue
        ok = (spec.id, disclaimer_hash(spec.disclaimer)) in accepted
        out[spec.id] = {"transform": spec.id, "text": spec.disclaimer, "accepted": ok}
    return list(out.values())


def canonical(definition: Mapping[str, Any]) -> bytes:
    return json.dumps(
        definition, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode()


def freeze(defn: MachineDef, ref: str) -> tuple[dict[str, Any], str]:
    """La definición que se congela al lanzar (con `id` = `ref`) y su SHA-256 (JSON canónico)."""
    data = json.loads(json.dumps(dict(defn.raw)))
    data["id"] = ref
    return data, hashlib.sha256(canonical(data)).hexdigest()


def thaw(definition: Mapping[str, Any]) -> MachineDef:
    """La `MachineDef` de una definición congelada o guardada (ya validada)."""
    return machine_from_data(dict(definition))
