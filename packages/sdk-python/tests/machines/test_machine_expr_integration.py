"""E1 + E2 juntos: el validador usa el analizador real de expresiones (sin sustituto)."""

from pathlib import Path

import pytest

from rastro_sdk.catalog import Catalog
from rastro_sdk.loader import load_catalog
from rastro_sdk.machines.load import load_machine
from rastro_sdk.machines.model import TransformInfo, blocking
from rastro_sdk.machines.validate import validate_machine

CORE = Path(__file__).resolve().parents[4] / "plugins" / "core"
T = {"core.dns.domain_to_ipv4": TransformInfo(("rastro.Domain",))}

YAML = """\
id: core.integra
display_name: Integración
input: rastro.Domain
steps:
  - run: core.dns.domain_to_ipv4
  - filter:
      type: rastro.IPv4Address
      where: "{where}"
"""


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_catalog([CORE])


def test_expresion_valida_con_el_analizador_real(catalog: Catalog) -> None:
    defn = load_machine(YAML.format(where="entity.ip_scope == 'public'"), source="core")
    assert blocking(validate_machine(defn, catalog, T)) == []


@pytest.mark.parametrize(
    ("where", "code"),
    [
        ("entity.ip_scope ==", "expr_syntax"),
        ("properties.__class__.x == 1", "expr_unknown_path"),
        ("value matches '(?=a)'", "regex_unsupported"),
    ],
)
def test_error_de_expresion_con_su_codigo_y_linea(catalog: Catalog, where: str, code: str) -> None:
    defn = load_machine(YAML.format(where=where), source="core")
    problems = blocking(validate_machine(defn, catalog, T))
    assert [p.code for p in problems] == [code]
    assert problems[0].path == "steps/1/filter/where"
    assert problems[0].line == 8
