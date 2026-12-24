"""`urls_for_day` en un proceso hijo con límites (modo `daily`; ADR 0015 punto 5; escaneo de
seguridad del 22/12/2026, F4/F16).

El índice del día (el sumario del BORME, por ejemplo) es contenido de fuera: analizarlo en el
worker podía llenar su memoria o parar su bucle. Aquí `urls_for_day` del paquete corre en
`python -m rastro_api.core.datasets.day_child`, con `RLIMIT_AS`, `RLIMIT_CPU` y `RLIMIT_FSIZE`.
La red sigue en el padre (SafeClient, anti-SSRF): cuando el hijo llama a `fetch(url)`, pide la
URL al padre por su salida estándar y recibe el cuerpo por su entrada. Protocolo, una línea JSON
por mensaje:

- padre → hijo: el trabajo (`DayJob`); luego, por cada petición, `{"ok": true, "size": n}` y
  `n` bytes, o `{"ok": false}` si la descarga falló (el padre guarda el error y lo da él);
- hijo → padre: `{"fetch": url}` por cada petición y, al acabar, `{"urls": [...]}`.

El índice tiene su propio tope (`INDEX_MAX_BYTES`, muy por debajo del `max_bytes` del conjunto),
como mucho `MAX_FETCHES` peticiones, y el resultado se recorta a `MAX_URLS` URL de hasta
`MAX_URL_LEN` caracteres. El error del paquete sale solo con su tipo, nunca con su texto.
"""

import asyncio
import json
import os
import re
import resource
import sys
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any

from rastro_api.core import childproc
from rastro_api.core.datasets.child import fixed_tail

INDEX_MAX_BYTES = 2 * 1024 * 1024  # un sumario real del BORME ocupa decenas de KiB
MAX_FETCHES = 8
MAX_URLS = 50
MAX_URL_LEN = 2048
CPU_SECONDS = 30
ERR_BYTES = 64 * 1024  # tope de lo que el hijo escribe en ficheros (su stderr)
LINE_LIMIT = 256 * 1024  # una línea del hijo: MAX_URLS x MAX_URL_LEN y holgura
EXIT_FAIL = 3


class DayFailed(Exception):
    """`urls_for_day` no terminó bien; el texto es para el error del día."""


@dataclass(frozen=True)
class DayJob:
    package_dir: str
    func: str  # datasets/<módulo>.py:urls_for_day
    day: str  # AAAA-MM-DD
    mem_mb: int
    cpu_seconds: int = CPU_SECONDS


# ---------------------------------------------------------------- hijo


def _limit(job: DayJob) -> None:
    if job.mem_mb > 0:
        size = job.mem_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (size, size))
    cpu = max(1, job.cpu_seconds)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (ERR_BYTES, ERR_BYTES))


class _Denied(Exception):
    pass


def _clean(found: object) -> list[str]:
    if not isinstance(found, list | tuple):
        raise TypeError("urls_for_day no devolvió una lista")
    return [u for u in found if isinstance(u, str) and len(u) <= MAX_URL_LEN][:MAX_URLS]


def run(job: DayJob, proto_in: Any, proto_out: Any) -> int:
    """Cuerpo del hijo (ya con los límites puestos). Devuelve el código de salida."""
    from rastro_sdk.datasets_spec import load_dataset_function
    from rastro_sdk.errors import CatalogError
    from rastro_sdk.loader import load_manifest

    try:
        func = load_dataset_function(load_manifest(Path(job.package_dir)), job.func)
    except CatalogError:
        sys.stderr.write("no se pudo cargar urls_for_day del paquete")
        return EXIT_FAIL
    asked = 0

    async def fetch(url: str) -> bytes:
        nonlocal asked
        asked += 1
        if asked > MAX_FETCHES or not isinstance(url, str) or len(url) > MAX_URL_LEN:
            raise _Denied
        proto_out.write(json.dumps({"fetch": url}).encode() + b"\n")
        proto_out.flush()
        head = json.loads(proto_in.readline(1024) or b"{}")
        if not head.get("ok"):
            raise _Denied
        return bytes(proto_in.read(int(head["size"])))

    try:
        urls = _clean(asyncio.run(func(date.fromisoformat(job.day), fetch)))
    except _Denied:
        sys.stderr.write("descarga del índice rechazada")
        return EXIT_FAIL
    except MemoryError:
        sys.stderr.write("urls_for_day pasó del tope de memoria")
        return EXIT_FAIL
    except Exception as exc:  # urls_for_day es del paquete: solo el tipo, nunca el texto
        sys.stderr.write(f"urls_for_day lanzó {type(exc).__name__}")
        return EXIT_FAIL
    proto_out.write(json.dumps({"urls": urls}).encode() + b"\n")
    proto_out.flush()
    return 0


def main() -> int:
    proto_in = sys.stdin.buffer
    job = DayJob(**json.loads(proto_in.readline(64 * 1024)))
    _limit(job)
    proto_out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)  # lo que imprima el paquete no se mezcla con el protocolo
    return run(job, proto_in, proto_out)


# ---------------------------------------------------------------- padre


async def _reap(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is None:
        proc.kill()
    await proc.wait()


_FIXED = re.compile(
    r"(no se pudo cargar urls_for_day del paquete|descarga del índice rechazada"
    r"|urls_for_day pasó del tope de memoria|urls_for_day lanzó [A-Za-z_][A-Za-z0-9_]{0,80})\Z"
)


def _explain(code: int | None, err: bytes) -> str:
    text = err.decode("utf-8", "replace")[-300:].strip()
    # solo el mensaje fijo: lo que imprima el paquete va a stderr (pasada dirigida de F8)
    if code == EXIT_FAIL and (fixed := fixed_tail(text, _FIXED)):
        return fixed
    if code is not None and code < 0 and -code in (9, 24):  # SIGKILL / SIGXCPU
        return "urls_for_day pasó del tope de CPU o de memoria"
    return f"urls_for_day falló (código {code})"


async def _converse(
    proc: asyncio.subprocess.Process,
    job: DayJob,
    fetch: Callable[[str], Awaitable[bytes]],
    errors: list[Exception],
) -> list[str] | None:
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(json.dumps(asdict(job)).encode() + b"\n")
    await proc.stdin.drain()
    while line := await proc.stdout.readline():
        msg = json.loads(line)
        if not isinstance(msg, dict):
            raise DayFailed("respuesta ilegible del proceso de urls_for_day")
        if "urls" in msg:
            return _clean(msg["urls"])
        try:
            body = await fetch(str(msg.get("fetch", ""))[:MAX_URL_LEN])
        except Exception as exc:  # la descarga es del padre: su error se da tal cual
            errors.append(exc)
            proc.stdin.write(b'{"ok": false}\n')
        else:
            proc.stdin.write(json.dumps({"ok": True, "size": len(body)}).encode() + b"\n")
            proc.stdin.write(body)
        await proc.stdin.drain()
    return None


async def urls_in_child(
    job: DayJob,
    fetch: Callable[[str], Awaitable[bytes]],
    *,
    err_path: Path,
    timeout: float,  # noqa: ASYNC109
) -> list[str]:
    """Ejecuta `urls_for_day` en el hijo. Un error de `fetch` se relanza; los demás,
    `DayFailed`. Nunca queda un hijo vivo."""
    budget = childproc.BUDGET
    held = await budget.acquire(job.mem_mb)  # memoria de los hijos a la vez (pasada de F8)
    try:
        return await _urls(job, fetch, err_path=err_path, timeout=timeout)
    finally:
        budget.release(held)


async def _urls(
    job: DayJob,
    fetch: Callable[[str], Awaitable[bytes]],
    *,
    err_path: Path,
    timeout: float,  # noqa: ASYNC109
) -> list[str]:
    urls: list[str] | None = None
    errors: list[Exception] = []
    with err_path.open("wb") as err_file:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "rastro_api.core.datasets.day_child",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=err_file,
            limit=LINE_LIMIT,
            env=childproc.child_env(),  # sin secretos (pasada dirigida de F8)
        )
        try:
            async with asyncio.timeout(timeout):
                urls = await _converse(proc, job, fetch, errors)
                await proc.wait()
        except TimeoutError:
            raise DayFailed("urls_for_day pasó del plazo") from None
        except (ValueError, ConnectionError, TypeError):  # línea enorme, JSON roto, tubería rota
            if errors:  # el hijo murió tras un fallo de descarga: cuenta el fallo
                raise errors[0] from None
            raise DayFailed("respuesta ilegible del proceso de urls_for_day") from None
        finally:
            await asyncio.shield(_reap(proc))
    try:
        if errors:
            raise errors[0]
        if urls is None or proc.returncode != 0:
            raise DayFailed(_explain(proc.returncode, _tail(err_path)))
    finally:
        _unlink(err_path)
    return urls


def _tail(path: Path) -> bytes:
    return path.read_bytes()[-ERR_BYTES:]  # como mucho ERR_BYTES (RLIMIT_FSIZE del hijo)


def _unlink(path: Path) -> None:
    path.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
