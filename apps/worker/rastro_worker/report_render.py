"""Compone un informe en un proceso aparte que se mata al agotarse el tiempo (F3).

`asyncio.wait_for` sobre un hilo solo suelta la espera: el hilo seguía renderizando, con su memoria
y la GIL, y el usuario podía pedir otro. Aquí el trabajo es un proceso: al vencer el plazo, o si
la tarea se cancela, se mata y se espera a que muera antes de volver.
"""

import asyncio
import os
import pickle
import sys
from collections.abc import Sequence

from rastro_api.core.childproc import child_env
from rastro_sdk.reports import ReportData

MAX_OUTPUT = 256 * 1024 * 1024  # el informe ya hecho; más sería un fallo del plugin
# a la vez en todo el worker: cada render pesa cientos de MB y el contenedor tiene 1 GB
MAX_CONCURRENT = 1  # con el tope de memoria del hijo, dos a la vez no caben en el 1 GB del worker
_SLOTS = asyncio.Semaphore(MAX_CONCURRENT)
SLOT_WAIT = 300.0  # esperar turno también tiene tope: no queda un trabajo colgado sin fin


class RenderFailed(Exception):
    """El proceso hijo terminó con error (código distinto de 0 o salida desmedida)."""


# lo único de la configuración que necesita el hijo; el resto del entorno no le llega
CHILD_KEYS = ("RASTRO_PLUGINS_DIR", "RASTRO_REPORT_MEM_MB")


def _env() -> dict[str, str]:
    return child_env() | {k: os.environ[k] for k in CHILD_KEYS if k in os.environ}


def child_argv(format_id: str) -> list[str]:
    return [sys.executable, "-m", "rastro_worker.report_child", format_id]


async def _reap(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is None:
        proc.kill()
    await proc.wait()


async def render_report(
    format_id: str,
    data: ReportData | list[ReportData],
    timeout: float,  # noqa: ASYNC109 - el plazo es parte del contrato
    argv: Sequence[str] | None = None,
) -> bytes:
    """El fichero del informe. `TimeoutError` si pasa de `timeout` s (el hijo ya está muerto).

    `data` puede ir en una lista de un elemento: se saca de ella y se suelta al serializar, para
    que el worker no tenga a la vez los datos y su copia serializada (F7).
    """
    await asyncio.wait_for(_SLOTS.acquire(), SLOT_WAIT)  # serializar solo con el turno
    try:
        item = data.pop() if isinstance(data, list) else data
        payload = pickle.dumps(item, protocol=pickle.HIGHEST_PROTOCOL)
        del item, data
        proc = await asyncio.create_subprocess_exec(
            *(argv or child_argv(format_id)),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=_env(),  # sin la clave maestra ni las URL con contraseña (pasada de F8)
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(payload), timeout)
        finally:  # plazo vencido, cancelación o error: no queda ningún hijo vivo
            await asyncio.shield(_reap(proc))
    finally:
        _SLOTS.release()
    if proc.returncode != 0 or len(out) > MAX_OUTPUT:
        raise RenderFailed(f"exit {proc.returncode}")
    return out
