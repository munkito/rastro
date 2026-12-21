"""`gen_ts.py` también genera el contrato de machine para la web (F5 E2)."""

import importlib.util
from pathlib import Path
from types import ModuleType

from rastro_sdk.machines.model import BOOKMARK_COLORS, LIMITS, STEP_KINDS

GEN = Path(__file__).resolve().parents[3] / "schema" / "gen_ts.py"


def load_gen() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_ts_machines", GEN)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_genera_machine_def(tmp_path: Path) -> None:
    out = tmp_path / "c.ts"
    assert load_gen().main(["--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "export interface MachineDef {" in text
    assert "export type MachineStep =" in text
    assert "export interface MachineProblem {" in text
    assert "export type TransformLimit = " + " | ".join(str(n) for n in LIMITS) + ";" in text
    for color in BOOKMARK_COLORS:
        assert f"'{color}'" in text
    for kind in STEP_KINDS:
        assert f"  {kind}" in text or f"'{kind}'" in text
    assert "maxSteps: 50" in text and "maxBytes: 65536" in text


def test_el_fichero_del_repo_esta_al_dia() -> None:
    assert load_gen().main(["--check"]) == 0
