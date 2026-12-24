"""Procesos hijos que se pueden matar (ADR 0015 punto 5; F8 · D4): límites y espera con plazo.

Lo usan el análisis de los conjuntos de datos (`datasets/child.py`) y el de las importaciones
(`imports/parse_run.py`). El hijo pone sus límites con `set_limits` antes de importar nada pesado;
el padre lo lanza con `run_child`, que le pasa el trabajo por la entrada estándar, manda su stderr
a un fichero (con el tope de escritura del hijo: un analizador que imprime sin fin no llena la
memoria del worker) y lo mata si vence el plazo o si la tarea se cancela. No queda ningún hijo
vivo al salir, pase lo que pase.

El hijo recibe un entorno mínimo (`child_env`): nunca la clave maestra ni las URL de la BD y de
Redis con su contraseña, que el código del paquete o un fichero hostil podrían sacar. Y lo que los
hijos piden de memoria a la vez sale de un presupuesto del proceso (`BUDGET`, por su `RLIMIT_AS`):
si no cabe, el hijo espera turno (pasada dirigida del escaneo de F8).

Este módulo no importa nada pesado: se carga en el hijo antes de los límites.
"""

import asyncio
import os
import resource
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

ERR_BYTES = 300
SIGKILL, SIGSEGV, SIGXCPU, SIGXFSZ = 9, 11, 24, 25
# Lo que el hijo hereda del entorno: lo justo para que arranque Python; nada con secretos.
ENV_KEEP = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "TMPDIR",
    "PYTHONPATH",
    "PYTHONHOME",
)
# Memoria (`RLIMIT_AS`) de los hijos de un proceso a la vez. El worker tiene 1 GiB (docker-compose):
# 640 MiB para hijos (un análisis de importación de 512 MiB, o uno de conjuntos de 512, o dos
# vistas previas de 256 en la API) y el resto para el propio worker, que rehace lo leído
# (`parse_wire`) y aplica la importación. Decidido por Claude en la pasada dirigida de F8;
# revisable.
CHILD_MEM_BUDGET_MB = 640
WORKER_SELF_MB = 384
POLL = 0.05


def child_env() -> dict[str, str]:
    env = {k: os.environ[k] for k in ENV_KEEP if k in os.environ}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


class ChildBudget:
    """MiB reservables para hijos. Uno que pide más que el total (o sin tope, `mb <= 0`) reserva
    el total: corre solo. Con asyncio, comprobar y tomar sin `await` en medio es atómico."""

    def __init__(self, total_mb: int) -> None:
        self.total = self.free = total_mb

    async def acquire(self, mb: int) -> int:
        need = self.total if mb <= 0 else min(mb, self.total)
        while True:  # un `Event` del módulo quedaría atado al primer bucle de eventos
            if self.free >= need:
                self.free -= need
                return need
            await asyncio.sleep(POLL)

    def release(self, mb: int) -> None:
        self.free = min(self.total, self.free + mb)


BUDGET = ChildBudget(CHILD_MEM_BUDGET_MB)


@dataclass(frozen=True)
class ChildResult:
    returncode: int | None
    err: bytes  # los últimos `ERR_BYTES` de stderr
    timed_out: bool


def _cap(kind: int, value: int) -> None:
    """`value` sin pasar del techo duro heredado (con `ulimit -v`, pedir más daría ValueError)."""
    _soft, hard = resource.getrlimit(kind)
    if hard != resource.RLIM_INFINITY:
        value = min(value, hard)
    resource.setrlimit(kind, (value, value))


def set_limits(*, mem_mb: int, cpu_seconds: int, max_output_bytes: int) -> None:
    """Memoria virtual (`RLIMIT_AS`), CPU (`RLIMIT_CPU`, SIGXCPU al pasar) y lo que se puede
    escribir en un fichero (`RLIMIT_FSIZE`, SIGXFSZ). `mem_mb <= 0`: sin tope de memoria."""
    if mem_mb > 0:
        _cap(resource.RLIMIT_AS, mem_mb * 1024 * 1024)
    cpu = max(1, cpu_seconds)
    _soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
    top = cpu + 1 if hard == resource.RLIM_INFINITY else min(cpu + 1, hard)
    resource.setrlimit(resource.RLIMIT_CPU, (min(cpu, top), top))
    _cap(resource.RLIMIT_FSIZE, max_output_bytes)


async def reap(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is None:
        proc.kill()
    await proc.wait()


def tail(path: Path, nbytes: int = ERR_BYTES) -> bytes:
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - nbytes))
        return f.read()


def _unlink(path: Path) -> None:
    path.unlink(missing_ok=True)


async def run_child(
    argv: Sequence[str],
    payload: bytes,
    *,
    timeout: float,  # noqa: ASYNC109
    err_path: Path,
    mem_mb: int = 0,
) -> ChildResult:
    """Lanza `argv`, le escribe `payload` y espera como mucho `timeout` segundos. La salida
    estándar se descarta: el hijo escribe su resultado en un fichero que él mismo abre. Antes
    reserva `mem_mb` de `BUDGET` (el tope de memoria que se pondrá el hijo); la espera de turno
    no cuenta en el plazo."""
    budget = BUDGET
    held = await budget.acquire(mem_mb)
    try:
        return await _run(argv, payload, timeout, err_path)
    finally:
        budget.release(held)


async def _run(
    argv: Sequence[str],
    payload: bytes,
    timeout: float,  # noqa: ASYNC109
    err_path: Path,
) -> ChildResult:
    timed_out = False
    try:
        with err_path.open("wb") as err_file:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=err_file,
                env=child_env(),
            )
            try:
                await asyncio.wait_for(proc.communicate(payload), timeout)
            except TimeoutError:
                timed_out = True
            finally:  # plazo vencido, cancelación o error: no queda ningún hijo vivo
                await asyncio.shield(reap(proc))
        err = tail(err_path)
    finally:
        _unlink(err_path)
    return ChildResult(proc.returncode, err, timed_out)
