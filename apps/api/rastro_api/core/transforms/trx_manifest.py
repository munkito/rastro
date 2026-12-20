"""Lista de transforms de un servidor TRX, escrita a mano por el admin (F6 · E4).

TRX no tiene un listado estándar: el admin declara cada transform con los mismos campos que un
manifiesto `rastro-remote/1` (docs/api/remotos.md) más `trx_name`, el nombre con el que el
servidor TRX lo expone (`POST <url>/run/<trx_name>`). `version` es opcional (por defecto 1.0.0).

A diferencia del manifiesto leído de un servidor, aquí lo escribe una persona: un transform mal
declarado rechaza la lista entera (422) con todos los motivos, en vez de aceptarse a medias.
El resultado se guarda en `remote_servers.manifest` con la misma forma normalizada.
"""

import re
from collections.abc import Container
from typing import Any

from rastro_api.core.transforms.remote_manifest import (
    MAX_TRANSFORMS,
    ManifestError,
    normalize_transform,
)

PROTOCOL = "trx"
DEFAULT_VERSION = "1.0.0"
TRX_NAME_RE = re.compile(r"(?!\.{1,2}\Z)[A-Za-z0-9_.\-]{1,128}\Z")


class TrxListError(ManifestError):
    """La lista no vale. `problems` tiene un motivo por transform rechazado."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems)[:4000])
        self.problems = problems


def _one(raw: Any, catalog: Container[str]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("debe ser un objeto")
    trx_name = raw.get("trx_name")
    if not isinstance(trx_name, str) or not TRX_NAME_RE.match(trx_name):
        # «.» y «..» se normalizan en la URL y el POST saldría fuera de /run/: se rechazan.
        raise ValueError(
            "trx_name debe tener de 1 a 128 letras, cifras, '_', '.' o '-', y no ser «.» ni «..»"
        )
    t = normalize_transform({"version": DEFAULT_VERSION, **raw}, catalog)
    t["trx_name"] = trx_name
    return t


def parse_trx_transforms(items: Any, catalog: Container[str]) -> dict[str, Any]:
    """El manifiesto normalizado de un servidor TRX o `TrxListError`."""
    if not isinstance(items, list):
        raise TrxListError(["transforms debe ser una lista"])
    if len(items) > MAX_TRANSFORMS:
        raise TrxListError([f"más de {MAX_TRANSFORMS} transforms"])
    problems: list[str] = []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, raw in enumerate(items):
        label = repr(raw.get("id"))[:80] if isinstance(raw, dict) else f"#{i + 1}"
        try:
            t = _one(raw, catalog)
        except ValueError as exc:
            problems.append(f"transform {label}: {exc}")
            continue
        if t["id"] in seen:
            problems.append(f"transform {label}: id repetido")
            continue
        seen.add(t["id"])
        out.append(t)
    if problems:
        raise TrxListError(problems)
    return {"protocol": PROTOCOL, "server": {"name": "", "version": ""}, "transforms": out}
