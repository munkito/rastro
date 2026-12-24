"""Proceso hijo que analiza un fichero importado (F8 · D4, F8-07).

`python -m rastro_api.core.imports.parse_child` lee por la entrada estándar una línea JSON con el
trabajo (formato, carpeta de paquetes, nombre, mapeo, opciones, ruta de salida y límites) y, tras
ella, los bytes del fichero. Pone sus límites (`childproc.set_limits`) antes de importar el SDK y
el importador, analiza y escribe el `ParsedGraph` en JSON Lines (`parse_wire`) en la ruta de
salida. Si el análisis falla, la salida es una sola línea de error (`k: x`) y el código es
`EXIT_FAILED`: el padre la traduce. Lo que imprima el importador va a stderr, nunca a la salida.

Con `mode: preview` (escaneo de F8, F6) hace la vista previa del asistente en vez del análisis y
escribe un solo objeto JSON (el `Preview`): así tampoco la vista previa se lee en la API.

El mensaje de un fallo inesperado solo lleva el tipo de la excepción, nunca su texto (podría
llevar valores del fichero). El de un `FormatError` es el del importador, como antes.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any

from rastro_api.core import childproc

EXIT_FAILED = 3  # el análisis terminó con una línea de error en la salida
EXIT_LOAD = 5  # no se pudo cargar el importador


def _importer(plugins_dir: str, format_id: str) -> Any:
    """El `ImporterSpec` de `format_id`, cargando solo el paquete que lo declara."""
    from rastro_sdk.formats_loader import load_formats
    from rastro_sdk.loader import discover_packages, load_manifest

    for d in discover_packages(Path(plugins_dir)):
        pkg = load_manifest(d)
        if format_id.startswith(f"{pkg.id}."):
            imps, _ = load_formats(pkg)
            for spec in imps:
                if spec.id == format_id:
                    return spec
    return None


def _write_error(out: Path, line: str) -> int:
    with out.open("w", encoding="utf-8") as f:
        f.write(line + "\n")
    return EXIT_FAILED


def _plain(value: Any) -> Any:
    iso = getattr(value, "isoformat", None)
    return iso() if callable(iso) else str(value)


def _write_preview(spec: Any, src: Any, out: Path) -> None:
    from dataclasses import asdict

    if spec.preview_func is None:
        raise LookupError("sin vista previa")
    pv = asdict(spec.preview_func(src))
    with out.open("w", encoding="utf-8") as f:
        json.dump(pv, f, ensure_ascii=False, default=_plain)


def run(job: dict[str, Any], data: bytes) -> int:
    from rastro_api.core.imports.parse_wire import encode, error_line
    from rastro_sdk.errors import CatalogError
    from rastro_sdk.formats import ImportSource
    from rastro_sdk.read_errors import FormatError

    out = Path(job["out"])
    try:
        spec = _importer(job["plugins_dir"], job["format_id"])
    except CatalogError:
        spec = None
    if spec is None:
        sys.stderr.write("no se pudo cargar el importador")
        return EXIT_LOAD
    src = ImportSource(data, job["filename"], job["mapping"], dict(job["options"] or {}))
    try:
        if job.get("mode") == "preview":
            _write_preview(spec, src, out)
            return 0
        parsed = spec.parse(src)
        with out.open("w", encoding="utf-8") as f:
            for line in encode(parsed):
                f.write(line)
                f.write("\n")
    except MemoryError:
        return _write_error(out, error_line("memory"))
    except FormatError as exc:
        return _write_error(out, error_line("format", code=exc.code, message=exc.message))
    except Exception as exc:  # el importador es del paquete: cualquier fallo es suyo
        return _write_error(out, error_line("crash", type=type(exc).__name__))
    return 0


def main() -> int:
    job = json.loads(sys.stdin.buffer.readline())
    childproc.set_limits(
        mem_mb=int(job["mem_mb"]),
        cpu_seconds=int(job["cpu_seconds"]),
        max_output_bytes=int(job["max_output_bytes"]),
    )
    data = sys.stdin.buffer.read()
    os.dup2(2, 1)  # lo que imprima el importador no se mezcla con nada
    return run(job, data)


if __name__ == "__main__":
    raise SystemExit(main())
