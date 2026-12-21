"""Las cinco machines de ejemplo de `core` (F5-PLAN §1.10): forma, validador y referencias."""

from pathlib import Path

import pytest

from rastro_sdk.catalog import Catalog
from rastro_sdk.loader import load_catalog, load_manifest
from rastro_sdk.machines.load import load_machine
from rastro_sdk.machines.model import (
    MachineDef,
    ParallelStep,
    RunStep,
    TransformInfo,
    blocking,
)
from rastro_sdk.machines.validate import validate_machine
from rastro_sdk.transforms_loader import load_transforms
from rastro_sdk.verify import verify_package

PKG = Path(__file__).resolve().parents[1]
FILES = sorted((PKG / "machines").glob("*.yaml"))
IDS = [
    "core.cert_inventory",
    "core.domain_footprint",
    "core.exposed_surface",
    "core.hash_analysis",
    "core.ip_pivot",
]
KINDS = {"run", "parallel", "filter", "select", "bookmark", "delete_unselected", "prompt_user"}


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_catalog([PKG])


@pytest.fixture(scope="module")
def transforms() -> dict[str, TransformInfo]:
    return {s.id: TransformInfo.from_spec(s) for s in load_transforms(load_manifest(PKG))}


@pytest.fixture(scope="module")
def machines() -> dict[str, MachineDef]:
    return {m.id: m for m in (load_machine(p.read_bytes(), source="core") for p in FILES)}


def test_five_machines_with_expected_ids(machines: dict[str, MachineDef]) -> None:
    assert sorted(machines) == IDS
    assert [p.stem for p in FILES] == [i.removeprefix("core.") for i in IDS]


def test_verify_reports_five_machines() -> None:
    report = verify_package(PKG)
    assert report.ok, report.problems
    assert report.machines == 5


@pytest.mark.parametrize("mid", IDS)
def test_validates_against_catalog_and_transforms(
    mid: str,
    machines: dict[str, MachineDef],
    catalog: Catalog,
    transforms: dict[str, TransformInfo],
) -> None:
    assert blocking(validate_machine(machines[mid], catalog, transforms)) == []


@pytest.mark.parametrize("mid", IDS)
def test_run_steps_reference_installed_transforms(
    mid: str, machines: dict[str, MachineDef], transforms: dict[str, TransformInfo]
) -> None:
    machine = machines[mid]
    used = []
    for step in machine.steps:
        if isinstance(step, RunStep):
            used.append(step.transform)
        elif isinstance(step, ParallelStep):
            used += [b.transform for b in step.branches]
    used += [t.run for t in machine.triggers]
    assert used and all(t in transforms and transforms[t].enabled for t in used)


@pytest.mark.parametrize("mid", IDS)
def test_has_both_names_and_a_description(mid: str, machines: dict[str, MachineDef]) -> None:
    m = machines[mid]
    assert m.display_name and m.display_name_en and m.description.strip()


def test_domain_footprint_needs_no_api_key(
    machines: dict[str, MachineDef], transforms: dict[str, TransformInfo]
) -> None:
    """Para que el E2E corra sin claves: nada de VirusTotal y ningún transform con clave."""
    steps = machines["core.domain_footprint"].steps
    runs: list[str] = []
    for step in steps:
        if isinstance(step, RunStep):
            runs.append(step.transform)
        elif isinstance(step, ParallelStep):
            runs += [b.transform for b in step.branches]
    assert not any("virustotal" in r for r in runs)
    assert not any(transforms[r].requires_api_key for r in runs)
    assert runs[-1] == "core.rdap.domain" and transforms[runs[-1]].personal_data


def test_rdap_comes_after_the_prompt(machines: dict[str, MachineDef]) -> None:
    names = [type(s).__name__ for s in machines["core.domain_footprint"].steps]
    assert names.index("PromptStep") < len(names) - 1
    assert names[names.index("PromptStep") + 1 :] == ["SelectStep", "RunStep"]


def test_hash_analysis_has_its_trigger(machines: dict[str, MachineDef]) -> None:
    m = machines["core.hash_analysis"]
    assert [(t.when, t.run) for t in m.triggers] == [
        ("entity.type == 'rastro.SHA256Hash'", "core.virustotal.hash")
    ]


def test_exposed_surface_proposes_a_weekly_schedule(machines: dict[str, MachineDef]) -> None:
    m = machines["core.exposed_surface"]
    assert m.schedule == "0 7 * * 1"
    assert [t.run for t in m.triggers] == ["core.nvd.cve"]


def test_cert_inventory_lists_current_certificates(machines: dict[str, MachineDef]) -> None:
    first = machines["core.cert_inventory"].steps[0]
    assert isinstance(first, RunStep)
    assert first.limit == 1000 and first.settings == {"include_expired": False}


def test_together_they_exercise_the_step_kinds(machines: dict[str, MachineDef]) -> None:
    seen = {
        {
            "RunStep": "run",
            "ParallelStep": "parallel",
            "FilterStep": "filter",
            "SelectStep": "select",
            "BookmarkStep": "bookmark",
            "DeleteUnselectedStep": "delete_unselected",
            "PromptStep": "prompt_user",
        }[type(s).__name__]
        for m in machines.values()
        for s in m.steps
    }
    assert seen == KINDS
