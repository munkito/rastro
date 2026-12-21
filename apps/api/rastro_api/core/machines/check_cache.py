"""Caché de la validación semántica de las machines (hallazgo de seguridad F11 del 21/12/2026).

`GET /api/machines` validaba en cada petición todas las machines listadas (analizar cada
expresión y compilar cada regex). El resultado solo depende de tres cosas, y esas son la clave:

- la huella de la definición (`fingerprint.of`, la misma que se congela al lanzar);
- la versión del catálogo (`Catalog.version`, un hash de su contenido);
- la huella de los transforms en uso (`transforms_key`: entradas, ajustes, si están habilitados,
  claves y disclaimers de cada uno).

Si cambia cualquiera, la clave es otra y se vuelve a validar: el resultado es el mismo que sin
caché. Vive en el proceso, con `MAX_ENTRIES` entradas (la menos usada sale primero).
"""

import hashlib
import json
import threading
from collections import OrderedDict
from collections.abc import Mapping
from typing import Any

from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.machines import fingerprint
from rastro_api.core.machines.registry import MachineEntry
from rastro_api.core.machines.validation import Check, Transforms, check
from rastro_sdk.machines.model import MachineDef

MAX_ENTRIES = 2_048

_lock = threading.Lock()
_checks: OrderedDict[tuple[str, str, str], Check] = OrderedDict()
# huella por definición cargada; se guarda la definición para que su `id` no se reutilice
_prints: OrderedDict[int, tuple[MachineDef, str]] = OrderedDict()


def _put(cache: OrderedDict[Any, Any], key: Any, value: Any) -> None:
    cache[key] = value
    while len(cache) > MAX_ENTRIES:
        cache.popitem(last=False)


def _get(cache: OrderedDict[Any, Any], key: Any) -> Any:
    hit = cache.get(key)
    if hit is not None:
        cache.move_to_end(key)
    return hit


def _plain(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value if isinstance(value, str | int | float | bool | None) else repr(value)


def transforms_key(transforms: Transforms) -> str:
    """Huella de lo que el validador mira de los transforms en uso (una vez por petición)."""
    data = {
        tid: [
            list(i.inputs),
            _plain(i.settings),
            i.enabled,
            i.requires_api_key,
            i.optional_api_key,
            i.personal_data,
            i.disclaimer,
        ]
        for tid, i in sorted(transforms.infos.items())
    }
    blob = json.dumps(data, sort_keys=True, separators=(",", ":"), default=repr)
    return hashlib.sha256(blob.encode()).hexdigest()


def _print_of(entry: MachineEntry, defn: MachineDef) -> str:
    with _lock:
        hit = _get(_prints, id(defn))
    if hit is not None and hit[0] is defn:
        return str(hit[1])
    fp = fingerprint.of(entry) or ""
    with _lock:
        _put(_prints, id(defn), (defn, fp))
    return fp


def cached_check(
    entry: MachineEntry, catalog: CatalogService, transforms: Transforms, tkey: str | None = None
) -> Check:
    """Como `check(entry.defn, ...)`, sin repetir el trabajo si nada de lo que mira cambió.
    `tkey` es `transforms_key(transforms)`, si ya se calculó para toda la petición."""
    defn = entry.defn
    if defn is None:
        return Check(entry.load_problems)
    tkey = tkey if tkey is not None else transforms_key(transforms)
    key = (_print_of(entry, defn), catalog.catalog.version, tkey)
    with _lock:
        hit = _get(_checks, key)
    if hit is None:
        hit = check(defn, catalog, transforms)
        with _lock:
            _put(_checks, key, hit)
    return Check(list(hit.problems))
