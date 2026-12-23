"""Análisis aislado de un conjunto de datos (F6b-1 D2; ADR 0015 punto 5).

`python -m rastro_api.core.datasets.child` lee un trabajo en JSON por la entrada estándar,
limita su memoria (`RLIMIT_AS`), su CPU (`RLIMIT_CPU`) y lo que puede escribir (`RLIMIT_FSIZE`),
carga el analizador del paquete y escribe cada registro como una línea JSON en `out`. Lo que no
es un `DatasetRecordIn` o no se puede serializar sale como `{"_bad": motivo}`: el padre lo cuenta
como descartado. El padre valida cada línea otra vez (`load.py`): aquí no se confía en nada.

Cada línea lleva además `_names`: el nombre y los alias ya normalizados (`names_of`), para que el
padre no normalice texto de fuera en su bucle de eventos.

`run_parser` es la parte del padre: lanza el hijo, le pone plazo y lo mata si vence o si la
tarea se cancela. Si el hijo muere, vence o pasa un tope, `ParseFailed` (la generación vigente
no se toca). El mensaje solo lleva el tipo de la excepción del analizador, nunca su texto (podría
llevar valores de registros).

Este módulo no importa nada pesado al cargarse: el hijo pone los límites antes de importar el SDK.
"""

import asyncio
import json
import os
import resource
import sys
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

MAX_NORM = 4 * 512  # tope de un nombre normalizado: 4 x MAX_NAME (NFKD puede alargarlo)
EXIT_PARSER = 3  # el analizador lanzó
EXIT_LIMIT = 4  # pasó max_records
EXIT_LOAD = 5  # no se pudo cargar el analizador
ERR_BYTES = 300


class ParseFailed(Exception):
    """El análisis no terminó bien; el texto es para `datasets.last_error`."""


@dataclass(frozen=True)
class ParseJob:
    package_dir: str
    parser: str  # datasets/<módulo>.py:<función>
    files: Mapping[str, str]  # URL -> ruta
    settings: Mapping[str, Any]
    partition: str | None
    out: str
    max_records: int
    mem_mb: int
    cpu_seconds: int
    max_output_bytes: int
    kind: str = "records"  # records | file (modo file, F6b-3: el extractor escribe `out`)


def _limit(job: ParseJob) -> None:
    if job.mem_mb > 0:
        size = job.mem_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (size, size))
    cpu = max(1, job.cpu_seconds)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (job.max_output_bytes, job.max_output_bytes))


def names_of(rec: Any) -> list[str]:
    """Nombre y alias normalizados, sin repetir y recortados a `MAX_NORM`. Se calculan aquí, con
    los límites del hijo, y no en el bucle del worker (escaneo del 22/12/2026, F5)."""
    from rastro_sdk.datasets import normalize_name

    seen: dict[str, None] = {}
    for text in (rec.name, *rec.aliases):
        if not isinstance(text, str):
            continue
        norm = normalize_name(text)[:MAX_NORM].strip()
        if norm:
            seen[norm] = None
    return list(seen)


def _line(rec: object) -> str:
    from rastro_sdk.datasets import DatasetRecordIn, record_to_dict

    if not isinstance(rec, DatasetRecordIn):
        return json.dumps({"_bad": f"no es un DatasetRecordIn ({type(rec).__name__})"})
    try:
        raw = record_to_dict(rec)
        if isinstance(raw.get("aliases", []), list) and isinstance(raw.get("name"), str):
            raw["_names"] = names_of(rec)
        return json.dumps(raw, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        return json.dumps({"_bad": "no se puede serializar en JSON"})


def run(job: ParseJob) -> int:
    """Cuerpo del hijo (ya con los límites puestos). Devuelve el código de salida."""
    from rastro_sdk.datasets_spec import load_dataset_function
    from rastro_sdk.errors import CatalogError
    from rastro_sdk.loader import load_manifest

    try:
        func = load_dataset_function(load_manifest(Path(job.package_dir)), job.parser)
    except CatalogError:
        sys.stderr.write("no se pudo cargar el analizador")
        return EXIT_LOAD
    files = {url: Path(p) for url, p in job.files.items()}
    if job.kind == "file":
        return _extract(func, files, job)
    count = 0
    with open(job.out, "w", encoding="utf-8") as out:
        try:
            for rec in func(files, dict(job.settings), job.partition):
                count += 1
                if count > job.max_records:
                    sys.stderr.write(f"más de {job.max_records} registros")
                    return EXIT_LIMIT
                out.write(_line(rec))
                out.write("\n")
        except MemoryError:
            sys.stderr.write("el analizador pasó del tope de memoria")
            return EXIT_PARSER
        except Exception as exc:  # el analizador es del paquete: cualquier fallo es suyo
            sys.stderr.write(f"el analizador lanzó {type(exc).__name__}")
            return EXIT_PARSER
    return 0


def _extract(func: Any, files: Mapping[str, Path], job: ParseJob) -> int:
    """Modo file: el extractor del paquete escribe un único fichero en `out` (el padre lo valida
    antes de usarlo). Lo que pase del tope de escritura lo corta `RLIMIT_FSIZE` (SIGXFSZ)."""
    out = Path(job.out)
    try:
        func(files, dict(job.settings), out)
    except MemoryError:
        sys.stderr.write("el extractor pasó del tope de memoria")
        return EXIT_PARSER
    except Exception as exc:  # el extractor es del paquete: cualquier fallo es suyo
        sys.stderr.write(f"el extractor lanzó {type(exc).__name__}")
        return EXIT_PARSER
    if not out.is_file() or out.is_symlink():
        sys.stderr.write("el extractor no dejó el fichero")
        return EXIT_PARSER
    return 0


def main() -> int:
    raw = json.loads(sys.stdin.read())
    job = ParseJob(**raw)
    _limit(job)
    os.dup2(2, 1)  # lo que imprima el analizador no se mezcla con nada
    return run(job)


# ---------------------------------------------------------------- padre


def child_argv() -> list[str]:
    return [sys.executable, "-m", "rastro_api.core.datasets.child"]


async def _reap(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is None:
        proc.kill()
    await proc.wait()


def _explain(code: int | None, err: bytes, timed_out: bool, job: ParseJob) -> str:
    if timed_out:
        return "el análisis pasó del plazo"
    text = err.decode("utf-8", "replace")[-ERR_BYTES:].strip()
    if code in (EXIT_PARSER, EXIT_LIMIT, EXIT_LOAD) and text:
        return text
    if code is not None and code < 0:
        sig = -code
        if sig in (9, 24):  # SIGKILL / SIGXCPU
            return "el analizador pasó del tope de CPU o de memoria"
        if sig == 25:  # SIGXFSZ
            return "el analizador escribió de más"
        return f"el analizador murió (señal {sig})"
    if "MemoryError" in text:
        return "el analizador pasó del tope de memoria"
    return f"el análisis falló (código {code})"


async def run_parser(job: ParseJob, *, timeout: float) -> Path:  # noqa: ASYNC109
    """Ejecuta el hijo y devuelve la ruta del JSON Lines. `ParseFailed` si no acaba bien."""
    payload = json.dumps(asdict(job)).encode()
    err_path = Path(f"{job.out}.err")
    timed_out = False
    # stderr a un fichero (con el tope de RLIMIT_FSIZE), no a una tubería: un analizador que
    # imprime sin fin no llena la memoria del worker
    with err_path.open("wb") as err_file:  # noqa: ASYNC230 - temporal local, sin espera de red
        proc = await asyncio.create_subprocess_exec(
            *child_argv(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=err_file,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        try:
            await asyncio.wait_for(proc.communicate(payload), timeout)
        except TimeoutError:
            timed_out = True
        finally:  # plazo vencido, cancelación o error: no queda ningún hijo vivo
            await asyncio.shield(_reap(proc))
    try:
        if timed_out or proc.returncode != 0:
            err = _tail(err_path)
            raise ParseFailed(_explain(proc.returncode, err, timed_out, job))
    finally:
        _unlink(err_path)
    return Path(job.out)


def _tail(path: Path) -> bytes:
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - ERR_BYTES))
        return f.read()


def _unlink(path: Path) -> None:
    path.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
