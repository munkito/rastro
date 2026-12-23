"""El generador de tipos TypeScript: contenido y modo --check."""

import importlib.util
import re
from pathlib import Path
from types import ModuleType

import pytest

HERE = Path(__file__).resolve().parent


def load_gen() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_ts", HERE.parent / "gen_ts.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gen = load_gen()


def test_generated_file_is_up_to_date() -> None:
    assert gen.main(["--check"]) == 0


def test_output_contents(tmp_path: Path) -> None:
    out = tmp_path / "c.ts"
    assert gen.main(["--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert len(set(re.findall(r"\| 'rastro\.[A-Za-z0-9]+'", text))) >= 43
    assert "export type EntityTypeId =" in text and "| 'rastro.MXRecord'" in text
    assert "export interface EntityType {" in text and "ancestors: EntityTypeId[];" in text
    assert "'infrastructure'" in text and "'device'" in text


def test_check_fails_when_stale_or_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "c.ts"
    assert gen.main(["--check", "--out", str(out)]) == 1  # no existe
    gen.main(["--out", str(out)])
    assert gen.main(["--check", "--out", str(out)]) == 0
    out.write_text(out.read_text() + "// editado a mano\n", encoding="utf-8")
    assert gen.main(["--check", "--out", str(out)]) == 1
    assert "no está al día" in capsys.readouterr().err


def test_invalid_catalog_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pkg = tmp_path / "plugins" / "x"
    pkg.mkdir(parents=True)
    (pkg / "package.yaml").write_text("id: x\n", encoding="utf-8")
    assert gen.main(["--plugins", str(tmp_path / "plugins"), "--out", str(tmp_path / "o.ts")]) == 1
    assert "ERROR" in capsys.readouterr().err


def test_entity_details_types(tmp_path: Path) -> None:
    out = tmp_path / "c.ts"
    assert gen.main(["--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "export interface EntityFact {" in text and "neighbors?: FactNeighbors;" in text
    assert "export type FactShow =" in text and "| 'min_max'" in text
    assert "property_max?: string;" in text and "| 'url'" in text
    assert "export const FACT_MATCH_WINDOW = 512;" in text
    assert "export type EntityDetailsResponse = Record<string, EntityFact[]>;" in text
