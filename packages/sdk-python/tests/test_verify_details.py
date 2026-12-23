"""Contrato `entity_details` (F6c · E1, ADR 0018): forma en el JSON Schema y reglas del
verificador (tipo, id único, `from` del paquete o de sus depends, `match` seguro, `min_max`)."""

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from rastro_sdk.loader import load_manifest
from rastro_sdk.verify import verify_package

CORE = Path(__file__).resolve().parents[3] / "plugins" / "core"

TRANSFORM = """
from rastro_sdk import transform


@transform(id="demo.tor.ip_exit", input="rastro.IPv4Address", version="1.0.0", active=False,
           outputs=["rastro.IPv4Address"], source_id="tor")
async def ip_exit(entity, ctx):
    return []
"""

PROP_FACT: dict[str, Any] = {
    "id": "exit",
    "label": "Salida de Tor",
    "label_en": "Tor exit",
    "property": ["tor_exit"],
    "format": "bool",
    "from": ["demo.tor.ip_exit"],
}
NEIGHBOR_FACT: dict[str, Any] = {
    "id": "spf",
    "label": "SPF",
    "label_en": "SPF",
    "neighbors": {
        "types": ["rastro.Phrase"],
        "labels": ["TXT"],
        "match": "^v=spf1",
        "show": "exists",
    },
    "format": "bool",
    "from": ["core.dns.domain_to_txt"],
}


def _package(root: Path, details: list[dict[str, Any]], *, depends: bool = True) -> Path:
    path = root / "demo"
    (path / "tests").mkdir(parents=True)
    (path / "transforms").mkdir()
    (path / "transforms" / "tor.py").write_text(TRANSFORM)
    manifest: dict[str, Any] = {
        "id": "demo",
        "version": "0.1.0",
        "contract": 1,
        "name": "Demo",
        "author": "Rastro",
        "license": "MIT",
        "depends": [{"id": "core", "version": ">=1.0.0"}] if depends else [],
        "sources": [
            {
                "id": "tor",
                "auth": "none",
                "docs_url": "https://metrics.torproject.org/",
                "license": "CC0",
                "test_call": "demo.tor.ip_exit",
            }
        ],
        "transforms": ["transforms/tor.py"],
        "entity_details": details,
    }
    (path / "package.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True))
    return path


def _details(*facts: dict[str, Any], type_id: str = "rastro.IPv4Address") -> list[dict[str, Any]]:
    return [{"type": type_id, "facts": [copy.deepcopy(f) for f in facts]}]


def _fact(base: dict[str, Any], **over: Any) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if v is None:
            out.pop(k, None)
        else:
            out[k] = v
    return out


def _neighbors(**over: Any) -> dict[str, Any]:
    n = dict(NEIGHBOR_FACT["neighbors"])
    for k, v in over.items():
        if v is None:
            n.pop(k, None)
        else:
            n[k] = v
    return _fact(NEIGHBOR_FACT, neighbors=n)


def _problems(root: Path, details: list[dict[str, Any]], **kw: Any) -> list[str]:
    return verify_package(_package(root, details, **kw), [CORE]).problems


def test_valid_details_are_counted(tmp_path: Path) -> None:
    details = [
        *_details(PROP_FACT),
        *_details(NEIGHBOR_FACT, type_id="rastro.Domain"),
    ]
    report = verify_package(_package(tmp_path, details), [CORE])
    assert report.ok, report.problems
    assert report.details == 2


def test_inherited_type_and_same_id_on_other_type_ok(tmp_path: Path) -> None:
    # rastro.MXRecord hereda de DNSName: es un tipo del catálogo y vale
    details = [*_details(PROP_FACT, type_id="rastro.MXRecord"), *_details(PROP_FACT)]
    assert _problems(tmp_path, details) == []


def test_unknown_type(tmp_path: Path) -> None:
    problems = _problems(tmp_path, _details(PROP_FACT, type_id="rastro.Nope"))
    assert any("rastro.Nope" in p and "tipo" in p for p in problems), problems


def test_unknown_neighbor_type(tmp_path: Path) -> None:
    problems = _problems(tmp_path, _details(_neighbors(types=["rastro.Nope"])))
    assert any("rastro.Nope" in p for p in problems), problems


def test_repeated_fact_id_in_same_type(tmp_path: Path) -> None:
    # también repartido en dos entradas del mismo tipo
    details = [*_details(PROP_FACT), *_details(_fact(PROP_FACT, label="Otra"))]
    problems = _problems(tmp_path, details)
    assert any("exit" in p and "repetido" in p for p in problems), problems


@pytest.mark.parametrize(
    "tid",
    [
        "otro.tor.ip_exit",  # paquete del que no depende
        "demo.tor.nope",  # del paquete, pero no existe
        "core.dns.nope",  # de su depends, pero no existe
    ],
)
def test_from_must_be_known_transform_of_package_or_depends(tmp_path: Path, tid: str) -> None:
    problems = _problems(tmp_path, _details(_fact(PROP_FACT, **{"from": [tid]})))
    assert any(tid in p and "from" in p for p in problems), problems


def test_from_of_dependency_needs_depends(tmp_path: Path) -> None:
    problems = _problems(tmp_path, _details(NEIGHBOR_FACT, type_id="rastro.Domain"), depends=False)
    assert any("core.dns.domain_to_txt" in p for p in problems), problems


@pytest.mark.parametrize(
    "fact",
    [
        _fact(PROP_FACT, neighbors=NEIGHBOR_FACT["neighbors"]),  # las dos clases
        _fact(PROP_FACT, property=None),  # ninguna
        _fact(PROP_FACT, property=[]),
        _fact(PROP_FACT, format="html"),
        _fact(PROP_FACT, label_en=None),
        _fact(PROP_FACT, extra=1),
        _fact(PROP_FACT, id="Mal-Id"),
        _fact(PROP_FACT, **{"from": ["no-es-un-id"]}),
        _fact(PROP_FACT, **{"from": None}),
        _neighbors(show="table"),
        _neighbors(max=0),
        _neighbors(max=51),
        _neighbors(types=[]),
        _neighbors(match="a" * 201),
        _neighbors(show="min_max"),  # sin property
        _neighbors(property_max="last_seen"),  # property_max sin min_max
        _neighbors(show="list", property="first_seen", property_max="last_seen"),
        _neighbors(extra=1),
    ],
)
def test_schema_rejects_malformed_facts(tmp_path: Path, fact: dict[str, Any]) -> None:
    assert _problems(tmp_path, _details(fact)), fact


def test_min_max_with_property_and_property_max_ok(tmp_path: Path) -> None:
    fact = _neighbors(
        types=["rastro.DNSName"],
        labels=["certificado"],
        match=None,
        show="min_max",
        property="first_seen",
        property_max="last_seen",
    )
    assert _problems(tmp_path, _details(_fact(fact, format="date"), type_id="rastro.Domain")) == []


def test_limits_on_lists(tmp_path: Path) -> None:
    many = [_fact(PROP_FACT, id=f"f{i}") for i in range(51)]
    assert _problems(tmp_path / "a", [{"type": "rastro.IPv4Address", "facts": many}])
    assert _problems(tmp_path / "b", [{"type": "rastro.IPv4Address", "facts": []}])


@pytest.mark.parametrize(
    "pattern",
    [
        "(",  # no compila
        "(a+)+$",
        "(a*)*",
        "(?:a|aa)+",
        "(\\d{1,3})*",
        "(a)\\1",  # referencia hacia atrás
        "(?P<x>a)(?P=x)",
        "\\k<x>",
        "a(?=b)",
        "a(?!b)",
        "(?<=a)b",
        "(?<!a)b",
        "(?i)spf",
        "a{1,600}",  # más que la ventana de 512
        "a**",
        "a++",  # posesivo: Python sí, el navegador no
        "[]a]",  # dialectos distintos
        "a{",  # llave sin escapar
        "\\d+\\d+\\d+\\d+",  # demasiadas repeticiones variables
        "\\p{L}",
    ],
)
def test_unsafe_match_is_rejected(tmp_path: Path, pattern: str) -> None:
    problems = _problems(tmp_path, _details(_neighbors(match=pattern)))
    assert any("match" in p for p in problems), (pattern, problems)


@pytest.mark.parametrize(
    "pattern",
    [
        "^v=spf1",
        "^v=DMARC1;\\s*p=(none|quarantine|reject)",
        "^[A-Za-z0-9._%+-]+@example\\.com$",
        "^\\d{4}-\\d{2}-\\d{2}$",
        "(com|net)?$",
        "^(?:ab){2}c*?$",
        "\\bcloudflare\\b",
        "[\\[\\]{}]",
        "x\\.y\\/z",
    ],
)
def test_safe_match_is_accepted(tmp_path: Path, pattern: str) -> None:
    assert _problems(tmp_path, _details(_neighbors(match=pattern))) == [], pattern


def test_manifest_loads_details(tmp_path: Path) -> None:
    path = _package(tmp_path, _details(PROP_FACT))
    assert load_manifest(path).manifest["entity_details"][0]["facts"][0]["id"] == "exit"


def test_cadena_de_alternativas_rechazada() -> None:
    """Pasada dirigida de F6c: `(.|..)` encadenado crece como 2^n aunque ningún grupo se repita."""
    from rastro_sdk.details_spec import match_problem

    assert match_problem("(.|..)" * 8) is None
    problem = match_problem("(.|..)" * 9)
    assert problem is not None and "alternativas" in problem
