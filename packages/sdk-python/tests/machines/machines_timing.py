"""Tiempos relativos para las pruebas de rendimiento de las expresiones (F5 · E1).

Un umbral absoluto (10 ms) no es estable en los runners de la CI: un pico de planificación o del
recolector basta para pasarlo. Lo que protege de verdad contra la explosión es el tope de coste del
evaluador (`MAX_COST`) y que las regex son RE2 (lineales); estas pruebas solo vigilan que nada se
dispare **en órdenes de magnitud**. Por eso:

- la referencia se mide en la misma ejecución (lo que tarda una expresión corriente);
- un caso lento se repite y cuenta la mejor de varias medidas (quita el ruido del sistema);
- el límite es `FACTOR` veces la referencia. Hoy el peor caso del fuzz ronda 40 veces y la regex
  aceptada más cara, 25: el margen es de unas 5 veces, y una explosión real son miles.
"""

import time
from collections.abc import Callable

from rastro_sdk.machines.expr_eval import EntityView, evaluate
from rastro_sdk.machines.expr_parse import parse

FACTOR = 200
REFERENCE_EXPR = (
    "entity.type == 'core.IPv4Address' and entity.ip_scope in ['public', 'reserved'] and not"
    " (value startswith '10.' or value contains ':') and properties.port in [22, 80, 443, 3389]"
)
_VIEW = EntityView("core.IPv4Address", "10.0.0.1", {"port": 443}, "red")


def best_of(fn: Callable[[], object], runs: int = 5) -> float:
    """La mejor de `runs` medidas de `fn`, en segundos."""
    best = float("inf")
    for _ in range(runs):
        start = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - start)
    return best


def reference() -> float:
    """Lo que tarda en esta máquina analizar y evaluar una expresión corriente (la mejor de 7
    tandas de 20)."""
    return best_of(lambda: [evaluate(parse(REFERENCE_EXPR), _VIEW) for _ in range(20)], 7) / 20


def limit() -> float:
    return FACTOR * reference()
