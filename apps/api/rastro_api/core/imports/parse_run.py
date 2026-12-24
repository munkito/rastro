"""El padre del análisis aislado de una importación (F8 · D4, F8-07).

`parse_isolated` lanza `parse_child` con plazo (`RASTRO_IMPORT_PARSE_SECONDS`) y tope de memoria
(`RASTRO_IMPORT_PARSE_MEM_MB`), espera y lee lo que dejó. Si el hijo vence el plazo se mata y es
`ParseTimeout`; si pasa del tope de memoria, de CPU o de escritura, o muere, es `ParseKilled`. Un
`FormatError` del importador vuelve como `FormatError`, con su código y su mensaje, y un fallo
inesperado como `ParserCrashed` con el tipo de la excepción: el worker los enseña como antes.

Los temporales (salida y stderr) van en una carpeta propia, dentro de `RASTRO_DATASET_TMP_DIR`
si se definió (en Docker, /tmp es RAM), y se borran al acabar, pase lo que pase; las que dejó un
worker muerto a mitad se borran al empezar la siguiente, pasadas 6 h sin cambios (`tmpsweep`).
"""

import asyncio
import json
import shutil
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from rastro_api.core import childproc, tmpsweep
from rastro_api.core.imports import parse_wire
from rastro_api.core.imports.parse_child import EXIT_FAILED, EXIT_LOAD
from rastro_api.core.imports.parse_wire import (
    MAX_ERROR_LINE,
    BadOutput,
    WireLimit,
    decode,
    read_lines,
)
from rastro_sdk.formats import ParsedGraph
from rastro_sdk.read_errors import FormatError

OUTPUT_SLACK = 1024 * 1024
TIMEOUT_MSG = "El fichero tarda demasiado en leerse"
MEMORY_MSG = "El fichero necesita demasiada memoria para leerse"
OUTPUT_MSG = "Lo leído del fichero ocupa demasiado"
DIED_MSG = "El proceso que lee el fichero terminó de forma inesperada"


class ParseTimeout(TimeoutError):
    """Venció el plazo: el hijo ya está muerto."""


class ParseKilled(Exception):
    """El hijo pasó de un tope o murió; el texto es para el usuario."""


class ParserCrashed(Exception):
    """El importador lanzó algo que no es `FormatError`; el texto es el tipo de la excepción."""


def child_argv() -> list[str]:
    return [sys.executable, "-m", "rastro_api.core.imports.parse_child"]


def output_cap() -> int:
    """Lo que el hijo puede escribir: lo que el padre admite (`parse_wire`), no un múltiplo de la
    subida. Así lo que el worker rehace en memoria cabe en la suya (escaneo de F8, F1)."""
    ev = 4 * (parse_wire.MAX_EVIDENCE_BYTES // 3 + 1)
    return parse_wire.MAX_ITEMS_CHARS + ev + OUTPUT_SLACK


def _first_line(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            raw = json.loads(f.readline(MAX_ERROR_LINE))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) and raw.get("k") == "x" else {}


def _failure(code: int | None, out: Path) -> Exception:
    if code == EXIT_FAILED:
        err = _first_line(out)
        kind = err.get("kind")
        if kind == "format":
            return FormatError(str(err.get("code", "unreadable")), str(err.get("message", "")))
        if kind == "crash":
            return ParserCrashed(str(err.get("type", "Exception"))[:80])
        if kind == "memory":
            return ParseKilled(MEMORY_MSG)
    if code == EXIT_LOAD:
        return FormatError("unsupported_format", "El formato ya no está instalado")
    if code is not None and code < 0:
        if -code in (childproc.SIGKILL, childproc.SIGSEGV):
            return ParseKilled(MEMORY_MSG)  # el núcleo lo mata o el tope de AS lo tumba
        if -code == childproc.SIGXCPU:
            return ParseTimeout(TIMEOUT_MSG)
        if -code == childproc.SIGXFSZ:
            return ParseKilled(OUTPUT_MSG)
    return ParseKilled(DIED_MSG)


def _read(out: Path) -> ParsedGraph:
    with out.open("r", encoding="utf-8") as f:
        return decode(read_lines(f))


PREVIEW_OUTPUT_BYTES = 4 * 1024 * 1024  # una vista previa son 20 filas
TMP_PREFIX = "rastro-import-"
# restos de un worker muerto a mitad: ninguna importación dura tanto sin escribir nada
STALE_TMP_SECONDS = 6 * 3600


def _workdir(tmp_dir: str | None) -> Path:
    """Carpeta propia; antes, barre las que dejó un proceso muerto (pasada dirigida de F8)."""
    tmpsweep.sweep(tmp_dir, TMP_PREFIX, STALE_TMP_SECONDS)
    return Path(tempfile.mkdtemp(prefix=TMP_PREFIX, dir=tmp_dir or None))


async def _spawn(
    work: Path,
    job: dict[str, Any],
    data: bytes,
    timeout: float,  # noqa: ASYNC109
) -> Path:
    """Lanza el hijo con `job` y espera; devuelve la salida o lanza el error que toca."""
    out = work / "parsed.jsonl"
    job = {
        **job,
        "out": str(out),
        # la CPU, de respaldo: el plazo de reloj es el que manda
        "cpu_seconds": int(timeout) + 5,
    }
    payload = json.dumps(job).encode() + b"\n" + data
    res = await childproc.run_child(
        child_argv(), payload, timeout=timeout, err_path=work / "stderr", mem_mb=int(job["mem_mb"])
    )
    if res.timed_out:
        raise ParseTimeout(TIMEOUT_MSG)
    if res.returncode != 0:
        raise _failure(res.returncode, out)
    return out


def _job(
    plugins_dir: Path | str,
    format_id: str,
    filename: str,
    mapping: Mapping[str, Any] | None,
    options: Mapping[str, Any],
    mem_mb: int,
    max_output_bytes: int,
) -> dict[str, Any]:
    return {
        "plugins_dir": str(plugins_dir),
        "format_id": format_id,
        "filename": filename,
        "mapping": dict(mapping) if mapping is not None else None,
        "options": dict(options),
        "mem_mb": mem_mb,
        "max_output_bytes": max_output_bytes,
    }


async def parse_isolated(
    *,
    plugins_dir: Path | str,
    format_id: str,
    data: bytes,
    filename: str,
    mapping: Mapping[str, Any] | None,
    options: Mapping[str, Any],
    timeout: float,  # noqa: ASYNC109
    mem_mb: int,
    max_output_bytes: int,
    tmp_dir: str | None = None,
) -> ParsedGraph:
    work = _workdir(tmp_dir)
    try:
        job = _job(plugins_dir, format_id, filename, mapping, options, mem_mb, max_output_bytes)
        out = await _spawn(work, job, data, timeout)
        try:
            # fuera del bucle de eventos: con cientos de miles de líneas lo bloquearía
            return await asyncio.to_thread(_read, out)
        except WireLimit as exc:
            raise ParseKilled(str(exc)) from None
        except (BadOutput, OSError, UnicodeDecodeError):
            raise ParseKilled(DIED_MSG) from None
    finally:
        shutil.rmtree(work, ignore_errors=True)


async def preview_isolated(
    *,
    plugins_dir: Path | str,
    format_id: str,
    data: bytes,
    filename: str,
    options: Mapping[str, Any],
    timeout: float,  # noqa: ASYNC109
    mem_mb: int,
    tmp_dir: str | None = None,
) -> dict[str, Any]:
    """La vista previa en un hijo con plazo y tope de memoria (escaneo de F8, F6): lo que el
    importador necesite para leer el fichero no cuenta en la memoria de la API."""
    work = _workdir(tmp_dir)
    try:
        job = {
            **_job(plugins_dir, format_id, filename, None, options, mem_mb, PREVIEW_OUTPUT_BYTES),
            "mode": "preview",
        }
        out = await _spawn(work, job, data, timeout)
        try:
            pv = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ParseKilled(DIED_MSG) from None
        if not isinstance(pv, dict):
            raise ParseKilled(DIED_MSG)
        return pv
    finally:
        shutil.rmtree(work, ignore_errors=True)
