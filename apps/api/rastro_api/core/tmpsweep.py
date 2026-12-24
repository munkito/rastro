"""Restos de carpetas temporales de un worker que murió a mitad (pasada dirigida de F8).

Las importaciones (`rastro-import-*`) y las descargas de conjuntos de datos (`rastro-ds-*`) usan
carpetas propias dentro de `RASTRO_DATASET_TMP_DIR`, un volumen que sobrevive a los reinicios, y
las borran al acabar. Si el proceso muere (OOM, `kill -9`), se quedaban para siempre, con datos
del fichero o de la descarga. `sweep` borra las de un prefijo en las que nada ha cambiado en
`older_than` segundos: un trabajo en curso sigue escribiendo o es más reciente que el plazo.
"""

import os
import shutil
import time
from pathlib import Path

from rastro_api.logging_setup import log


def _newest(path: Path) -> float:
    """La modificación más reciente de la carpeta o de lo que tiene dentro (sin seguir enlaces)."""
    newest = path.lstat().st_mtime
    for dirpath, dirnames, filenames in os.walk(path):
        for name in (*dirnames, *filenames):
            try:
                newest = max(newest, os.lstat(os.path.join(dirpath, name)).st_mtime)
            except OSError:
                continue
    return newest


def sweep(root: str | None, prefix: str, older_than: float) -> int:
    """Borra las carpetas `root/<prefix>*` sin cambios en `older_than` segundos; devuelve cuántas.
    Sin `root` (temporales del sistema, en RAM en Docker) no hace nada. Nunca lanza."""
    if not root:
        return 0
    try:
        entries = list(os.scandir(root))
    except OSError:
        return 0
    limit, removed = time.time() - older_than, 0
    for entry in entries:
        if not entry.name.startswith(prefix) or not entry.is_dir(follow_symlinks=False):
            continue
        try:
            if _newest(Path(entry.path)) >= limit:
                continue
        except OSError:
            continue
        shutil.rmtree(entry.path, ignore_errors=True)
        removed += 1
    if removed:
        log.info("tmp.swept", prefix=prefix, removed=removed)
    return removed
