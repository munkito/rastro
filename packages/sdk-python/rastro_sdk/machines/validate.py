"""Validador semántico de una machine ya cargada (F5-PLAN §1.1-§1.7, §2.2).

Comprueba lo que el JSON Schema no puede: tipos de entidad del catálogo, transforms conocidos y
habilitados, aplicabilidad del primer `run` a la entrada, `settings` declarados y no
`admin_only`, topes que cruzan pasos, expresiones, triggers y cron.

**Costura con E1.** Las expresiones se analizan con `parse_expr`, que por defecto es
`rastro_sdk.machines.expr_parse.parse` (E1), importado al usarlo. Debe lanzar un error con
`code`, `pos` (desde 0, en el texto de la expresión) y `message`; cualquier otra excepción se
propaga. Las pruebas pasan su propio `parse_expr`.
"""

import importlib
import re
from collections.abc import Callable, Iterator, Mapping
from typing import Any, cast

from rastro_sdk.catalog import Catalog
from rastro_sdk.machines import cron
from rastro_sdk.machines.model import (
    MAX_STEPS,
    MAX_WAIT_TOTAL,
    FilterStep,
    MachineDef,
    ParallelStep,
    Problem,
    RunStep,
    SelectStep,
    TransformInfo,
    WaitStep,
)
from rastro_sdk.transform import SETTING_TYPES

ParseExpr = Callable[[str], object]
# `entity.type == 'X'` (y nada más): el trigger solo se dispara sobre ese tipo.
_TYPE_ONLY = re.compile(r"""^\s*entity\.type\s*==\s*(['"])([A-Za-z0-9_.]+)\1\s*$""")


def _default_parser() -> ParseExpr:
    module = importlib.import_module("rastro_sdk.machines.expr_parse")  # E1
    return cast(ParseExpr, module.parse)


class _Checker:
    def __init__(
        self,
        defn: MachineDef,
        catalog: Catalog,
        transforms: Mapping[str, TransformInfo],
        parse_expr: ParseExpr | None,
    ) -> None:
        self.defn, self.catalog, self.transforms = defn, catalog, transforms
        self.parse_expr = parse_expr
        self.out: list[Problem] = []

    def add(self, path: str, code: str, message: str, *, col_shift: int | None = None) -> None:
        line, col = self.defn.where(path)
        mark = self.defn.marks.get(path)
        if col_shift is not None and mark is not None and mark.offset is not None:
            col += mark.offset + col_shift
        self.out.append(Problem(path, line, col, code, message))

    def type_id(self, path: str, type_id: str) -> None:
        if type_id not in self.catalog:
            self.add(path, "unknown_type", f"tipo de entidad desconocido «{type_id}»")

    def transform(self, path: str, step: RunStep | str) -> TransformInfo | None:
        tid = step.transform if isinstance(step, RunStep) else step
        info = self.transforms.get(tid)
        if info is None:
            self.add(path, "unknown_transform", f"transform desconocido «{tid}»")
            return None
        if not info.enabled:
            msg = f"el transform «{tid}» está deshabilitado: la machine no estará disponible"
            self.add(path, "disabled_transform", msg)
        return info

    def run(self, base: str, step: RunStep) -> TransformInfo | None:
        info = self.transform(f"{base}/run", step)
        if info is not None:
            self.settings(f"{base}/settings", step, info)
        return info

    def settings(self, base: str, step: RunStep, info: TransformInfo) -> None:
        for key, value in step.settings.items():
            path = f"{base}/{key.replace('~', '~0').replace('/', '~1')}"
            decl = info.settings.get(key)
            if decl is None:
                self.add(path, "unknown_setting", f"«{step.transform}» no declara «{key}»")
            elif decl.get("admin_only"):
                self.add(path, "admin_only_setting", f"«{key}» solo lo fija un administrador")
            elif not _setting_ok(decl, value):
                self.add(path, "setting_type", f"«{key}» debe ser {decl.get('type')}")

    def applies(self, info: TransformInfo, type_id: str) -> bool:
        return any(self.catalog.applies_to(t, type_id) for t in info.inputs)

    def expr(self, path: str, text: str | None) -> None:
        if text is None:
            return
        if self.parse_expr is None:  # se importa solo si hay alguna expresión
            self.parse_expr = _default_parser()
        try:
            self.parse_expr(text)
        except Exception as exc:
            code, pos, message = (getattr(exc, a, None) for a in ("code", "pos", "message"))
            if not isinstance(code, str) or not isinstance(message, str):
                raise
            self.add(path, code, message, col_shift=pos if isinstance(pos, int) else None)


def _setting_ok(decl: Mapping[str, Any], value: Any) -> bool:
    kinds = SETTING_TYPES.get(str(decl.get("type")))
    if kinds is None:
        return True
    return isinstance(value, kinds) and (decl["type"] == "boolean") == isinstance(value, bool)


def _runs(defn: MachineDef) -> Iterator[tuple[str, RunStep]]:
    for i, step in enumerate(defn.steps):
        if isinstance(step, RunStep):
            yield f"steps/{i}", step
        elif isinstance(step, ParallelStep):
            for j, branch in enumerate(step.branches):
                yield f"steps/{i}/parallel/{j}", branch


def _first_run_applicable(c: _Checker) -> None:
    """El primer `run` (o `parallel`) se aplica a cada tipo que puede llegarle."""
    current = list(c.defn.inputs)
    for i, step in enumerate(c.defn.steps):
        if isinstance(step, FilterStep | SelectStep) and step.type is not None:
            current = [step.type]
            continue
        if isinstance(step, RunStep):
            path, branches = f"steps/{i}/run", [step]
        elif isinstance(step, ParallelStep):
            path, branches = f"steps/{i}/parallel", list(step.branches)
        else:
            continue
        infos = [c.transforms.get(b.transform) for b in branches]
        if any(info is None for info in infos):
            return  # ya se avisó del desconocido
        for type_id in current:
            if type_id in c.catalog and not any(
                c.applies(info, type_id) for info in infos if info is not None
            ):
                names = ", ".join(b.transform for b in branches)
                c.add(path, "not_applicable", f"«{names}» no se aplica a «{type_id}»")
        return


def _limits(c: _Checker) -> None:
    total = sum(len(s.branches) if isinstance(s, ParallelStep) else 1 for s in c.defn.steps)
    if total > MAX_STEPS:
        msg = f"tiene {total} pasos contando las ramas de parallel (máximo {MAX_STEPS})"
        c.add("steps", "too_many_steps", msg)
    waited = sum(s.seconds for s in c.defn.steps if isinstance(s, WaitStep))
    if waited > MAX_WAIT_TOTAL:
        msg = f"las esperas suman {waited} s (máximo {MAX_WAIT_TOTAL})"
        c.add("steps", "wait_total", msg)


def _triggers(c: _Checker) -> None:
    for i, trig in enumerate(c.defn.triggers):
        c.expr(f"triggers/{i}/when", trig.when)
        info = c.transform(f"triggers/{i}/run", trig.run)
        match = _TYPE_ONLY.match(trig.when)
        if match is None:
            continue
        type_id = match.group(2)
        if type_id not in c.catalog:
            c.add(f"triggers/{i}/when", "unknown_type", f"tipo de entidad desconocido «{type_id}»")
        elif info is not None and not c.applies(info, type_id):
            c.add(f"triggers/{i}/run", "not_applicable", f"«{trig.run}» no se aplica a «{type_id}»")


def validate_machine(
    defn: MachineDef,
    catalog: Catalog,
    transforms: Mapping[str, TransformInfo],
    *,
    parse_expr: ParseExpr | None = None,
) -> list[Problem]:
    """Problemas semánticos de una machine cargada con `load_machine`, ordenados por posición.

    `transforms` son los transforms instalados (habilitados o no) por id. Todos los problemas
    impiden guardar salvo `disabled_transform` (ver `model.blocking`).
    """
    c = _Checker(defn, catalog, transforms, parse_expr)
    if len(defn.inputs) == 1:
        c.type_id("input", defn.inputs[0])
    else:
        for i, type_id in enumerate(defn.inputs):
            c.type_id(f"input/{i}", type_id)
    for base, run_step in _runs(defn):
        c.run(base, run_step)
    _first_run_applicable(c)
    for i, step in enumerate(defn.steps):
        if isinstance(step, FilterStep | SelectStep):
            kind = "filter" if isinstance(step, FilterStep) else "select"
            if step.type is not None:
                c.type_id(f"steps/{i}/{kind}/type", step.type)
            c.expr(f"steps/{i}/{kind}/where", step.where)
    _limits(c)
    _triggers(c)
    if defn.schedule is not None:
        try:
            cron.parse(defn.schedule)
        except cron.CronError as exc:
            c.add("schedule", exc.code, exc.message)
    return sorted(c.out, key=lambda p: (p.line, p.col, p.path, p.code))
