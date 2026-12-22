"""`@transform(source_id=..., datasets=[...])` (F6b-1 D2 y D5) y `ReportData.attributions`."""

from collections.abc import Sequence
from typing import Any

import pytest

from rastro_sdk import OutEntity, TransformSpecError, spec_of, transform
from rastro_sdk.formats import ExportGraph
from rastro_sdk.reports import ReportData, ReportSpecError


async def _noop(entity: Any, ctx: Any) -> Sequence[OutEntity]:
    return []


def _make(**extra: Any) -> Any:
    deco = transform(
        id="infra.tor.ip_exit",
        input="rastro.IPv4Address",
        version="1.0.0",
        active=False,
        outputs=["rastro.IPv4Address"],
        **extra,
    )
    return deco(_noop)


def test_defaults_are_backwards_compatible() -> None:
    spec = spec_of(_make())
    assert spec.source_id is None and spec.datasets == ()


def test_source_and_datasets() -> None:
    spec = spec_of(_make(source_id="tor", datasets=["infra.tor_exits", "core.otro"]))
    assert spec.source_id == "tor"
    assert spec.datasets == ("infra.tor_exits", "core.otro")


@pytest.mark.parametrize("bad", ["", "Tor", "1tor", "tor.exits", "x" * 65, 3])
def test_bad_source_id(bad: object) -> None:
    with pytest.raises(TransformSpecError, match="source_id"):
        _make(source_id=bad)


@pytest.mark.parametrize(
    "bad",
    [
        "infra.tor_exits",  # texto suelto, no lista
        ["tor_exits"],  # sin paquete
        ["infra.Tor"],
        ["infra.tor.exits"],
        ["infra.tor_exits", "infra.tor_exits"],
        [f"infra.d{i}" for i in range(11)],
        [None],
    ],
)
def test_bad_datasets(bad: object) -> None:
    with pytest.raises(TransformSpecError, match="datasets"):
        _make(datasets=bad)


def _report(**extra: Any) -> ReportData:
    return ReportData(
        case={},
        graph=ExportGraph(name="g", case_name="c", entities=[], links=[], provenance={}, types={}),
        author="a",
        generated_at="2026-12-22T00:00:00Z",
        **extra,
    )


def test_report_attributions() -> None:
    assert _report().attributions == ()
    data = _report(attributions=[{"source": "BOE", "text": "Fuente: Agencia Estatal BOE"}])
    assert data.attributions[0]["source"] == "BOE"
    with pytest.raises(ReportSpecError, match="attributions"):
        _report(attributions=[{"source": "BOE"}])
