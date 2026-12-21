"""Presupuesto de evaluación compartido (auditoría F5/F6): `evaluate` limita una evaluación
(`MAX_COST`), pero un paso o un barrido evalúa miles de entidades. `Meter` suma el coste de todas
y cede el bucle de eventos cada `YIELD_EVERY` evaluaciones para no bloquear al worker.

Valores decididos por Claude; revisables."""

import asyncio

from rastro_sdk.machines import MAX_COST, EntityView, ExprCostExceeded, evaluate_counted
from rastro_sdk.machines.expr_parse import Expr

STEP_BUDGET = 1_000_000  # nodos por paso `filter`/`select` (10.000 entidades x 100 nodos)
SWEEP_BUDGET = 1_000_000  # nodos por barrido de un trigger, entre todos sus `when`
YIELD_EVERY = 256  # evaluaciones entre cesiones del bucle


class BudgetExhausted(ExprCostExceeded):
    """Se agotó el presupuesto total (no solo el de una evaluación)."""


class Meter:
    def __init__(self, budget: int) -> None:
        self.budget = budget
        self.spent = 0
        self.count = 0

    def evaluate(self, expr: Expr, view: EntityView) -> bool:
        left = self.budget - self.spent
        if left <= 0:
            raise BudgetExhausted("expr_cost", 0, "Se agotó el presupuesto de evaluación")
        try:
            ok, cost = evaluate_counted(expr, view, budget=min(MAX_COST, left))
        except ExprCostExceeded as exc:
            self.spent += min(MAX_COST, left)
            if left <= MAX_COST:
                raise BudgetExhausted(exc.code, exc.pos, str(exc)) from exc
            raise
        self.spent += cost
        return ok

    async def tick(self) -> None:
        """Cede el bucle cada `YIELD_EVERY` llamadas."""
        self.count += 1
        if self.count % YIELD_EVERY == 0:
            await asyncio.sleep(0)
