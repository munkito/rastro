"""Proceso hijo que compone un informe: `python -m rastro_worker.report_child ID` (F3).

Lee de la entrada estándar el `ReportData` (lo serializa el propio worker: aquí pickle es seguro,
no llega nada externo), carga el
plugin del formato y escribe el fichero en la salida estándar. Corre en su propio proceso para que
el worker pueda matarlo al agotarse el tiempo: un hilo de Python no se puede cancelar. Antes de
nada limita su memoria virtual, de modo que un informe desbocado da `MemoryError` en el hijo y no
tumba al worker.
"""

import os
import pickle
import resource
import sys

DEFAULT_MEM_MB = 768  # espacio de direcciones del hijo; el worker tiene 1 GB en total


def _limit_memory() -> None:
    mb = int(os.environ.get("RASTRO_REPORT_MEM_MB", DEFAULT_MEM_MB))
    if mb > 0:
        limit = mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def main(format_id: str) -> int:
    out = os.fdopen(os.dup(1), "wb")  # la salida real; lo que imprima una biblioteca va a stderr
    os.dup2(2, 1)
    _limit_memory()
    from rastro_api.core.reports.registry import load_report_registry

    data = pickle.loads(sys.stdin.buffer.read())  # noqa: S301 - lo envía el propio worker
    # sin `get_settings()`: el hijo no recibe la configuración completa (ni secretos), solo esto
    spec = load_report_registry(os.environ.get("RASTRO_PLUGINS_DIR")).writers[format_id]
    out.write(spec.write(data))
    out.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
