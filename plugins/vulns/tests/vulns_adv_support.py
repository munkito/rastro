"""Ayudas de las pruebas adversariales de `vulns` (F6b-1): carga por id, ejecución y filtros."""

import dataclasses
import json
from pathlib import Path
from typing import Any

import httpx

from rastro_sdk import InEntity, TransformSpec
from rastro_sdk.loader import load_manifest
from rastro_sdk.results import OutEntity
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
_SPECS: dict[str, TransformSpec] = {}

# Excepciones que delatan un fallo al leer datos ajenos: un transform debe saltar el dato o dar un
# error deliberado (ValueError, RuntimeError, QuotaExhausted, httpx.HTTPError...), nunca esto.
BAD = (
    KeyError,
    TypeError,
    AttributeError,
    IndexError,
    OverflowError,
    OSError,
    ZeroDivisionError,
    RecursionError,
)


def spec(tid: str) -> TransformSpec:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


async def call(
    tid: str,
    type_id: str,
    value: str,
    *,
    ctx: FakeContext | None = None,
    limit: int = 1000,
    **settings: Any,
) -> tuple[list[OutEntity], FakeContext]:
    s = spec(tid)
    async with httpx.AsyncClient(follow_redirects=True) as http:
        c = ctx or FakeContext(limit=limit, settings={**s.settings_defaults(), **settings})
        c.http = http
        if s.datasets and c.datasets.allowed is None:
            c.datasets.allowed = set(s.datasets)
        out = await s.func(InEntity(type_id, value, {}, "e1"), c)
    return list(out), c


async def attempt(
    tid: str, type_id: str, value: str, **kw: Any
) -> tuple[list[OutEntity] | None, BaseException | None, FakeContext | None]:
    """Devuelve (salida, None, ctx) o (None, excepción, None). No traga `BAD`: lo marca el test."""
    try:
        out, ctx = await call(tid, type_id, value, **kw)
    except Exception as exc:
        return None, exc, None
    return out, None, ctx


def dump(out: list[OutEntity]) -> str:
    return json.dumps([dataclasses.asdict(o) for o in out], default=str, ensure_ascii=False)


def props(out: list[OutEntity], key: str) -> list[Any]:
    return [o.properties[key] for o in out if key in o.properties]


def link_props(out: list[OutEntity]) -> str:
    return json.dumps([o.link_properties for o in out], default=str)


def jresp(body: Any, status: int = 200, **headers: str) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers)


def doh(name: str, rtype: int, data: str, status: int = 0) -> dict[str, Any]:
    ans = [{"name": name, "type": rtype, "TTL": 60, "data": data}] if data else []
    return {"Status": status, "Answer": ans}
