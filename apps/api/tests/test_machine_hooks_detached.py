"""Los ganchos de machine no leen atributos del ORM tras aplicar (F5 · E4).

Al aplicar con un catálogo nuevo, la fila de la ejecución puede quedar caducada; leer
`run.machine_run_id` entonces dispara una carga perezosa fuera de async (`MissingGreenlet`).
Los ganchos reciben los valores ya leídos, no la fila.
"""

import inspect

from rastro_worker import machine_hooks


def test_los_ganchos_reciben_valores_y_no_la_fila() -> None:
    for fn in (machine_hooks.record_applied, machine_hooks.ops_hint):
        params = list(inspect.signature(fn).parameters)
        assert "run" not in params, fn.__name__
        assert "machine_run_id" in params, fn.__name__
