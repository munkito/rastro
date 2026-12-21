"""Ayudas de las pruebas adversariales a ciegas de machines (sin ver la implementación)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from rastro_sdk.loader import load_catalog
from rastro_sdk.machines.load import load_machine  # type: ignore[import-not-found]
from rastro_sdk.machines.model import MachineError, Problem, TransformInfo

ROOT = Path(__file__).resolve().parents[4]

BASE = """\
id: core.m1
display_name: Prueba
input: rastro.Domain
steps:
  - run: core.dns.domain_to_ipv4
"""


@lru_cache(maxsize=1)
def catalog() -> Any:
    return load_catalog([ROOT / "plugins" / "core"])


def transforms(**over: TransformInfo) -> dict[str, TransformInfo]:
    t: dict[str, TransformInfo] = {
        "core.dns.domain_to_ipv4": TransformInfo(
            inputs=("rastro.Domain",),
            settings={"resolver": {"type": "string", "admin_only": True}},
        ),
        "core.dns.domain_to_mx": TransformInfo(inputs=("rastro.Domain",), settings={}),
        "core.crtsh.domain_to_subdomains": TransformInfo(
            inputs=("rastro.Domain",),
            settings={"include_expired": {"type": "boolean", "default": True}},
        ),
        "core.internetdb.ip": TransformInfo(inputs=("rastro.IPv4Address",), settings={}),
        "core.off.domain": TransformInfo(inputs=("rastro.Domain",), settings={}, enabled=False),
    }
    t.update(over)
    return t


def load(text: str | bytes, source: str = "core") -> Any:
    return load_machine(text, source=source)


def problems_of(text: str | bytes, source: str = "core") -> list[Problem]:
    try:
        load_machine(text, source=source)
    except MachineError as e:
        return list(e.problems)
    return []


def codes(text: str | bytes, source: str = "core") -> list[str]:
    return [p.code for p in problems_of(text, source)]


def steps_yaml(*steps: str, extra: str = "") -> str:
    body = "".join(f"  - {s}\n" for s in steps)
    return f"id: core.m1\ndisplay_name: P\ninput: rastro.Domain\n{extra}steps:\n{body}"
