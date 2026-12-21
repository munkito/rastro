"""`validate_machine`: referencias, aplicabilidad, ajustes, topes, expresiones, triggers y cron.

El analizador de expresiones es de E1 (`rastro_sdk.machines.expr_parse.parse`); aquí se sustituye
por uno falso a través del parámetro `parse_expr`.
"""

from collections.abc import Mapping
from pathlib import Path

import pytest
from machine_samples import GOOD, minimal

from rastro_sdk.catalog import Catalog
from rastro_sdk.loader import load_catalog
from rastro_sdk.machines.load import load_machine
from rastro_sdk.machines.model import MachineDef, Problem, TransformInfo, blocking
from rastro_sdk.machines.validate import validate_machine

CORE = Path(__file__).resolve().parents[4] / "plugins" / "core"
DNS = TransformInfo(("rastro.DNSName",), settings={"foo": {"type": "integer", "default": 1}})
T: dict[str, TransformInfo] = {
    "core.crtsh.domain_to_subdomains": TransformInfo(("rastro.Domain",)),
    "core.dns.domain_to_ipv4": DNS,
    "core.dns.domain_to_mx": DNS,
    "core.dns.a": DNS,
    "core.ip.only_v4": TransformInfo(("rastro.IPv4Address",)),
    "core.vt.hash": TransformInfo(
        ("rastro.Hash",),
        settings={
            "url": {"type": "string", "admin_only": True},
            "deep": {"type": "boolean"},
            "n": {"type": "integer"},
            "ratio": {"type": "number"},
        },
    ),
}


class FakeExprError(Exception):
    def __init__(self, code: str, pos: int, message: str) -> None:
        super().__init__(message)
        self.code, self.pos, self.message = code, pos, message


def fake_parse(text: str) -> object:
    """Falla con `expr_syntax` en la posición del primer «?» del texto."""
    if "?" in text:
        raise FakeExprError("expr_syntax", text.index("?"), "símbolo inesperado «?»")
    if "lookahead" in text:
        raise FakeExprError("regex_unsupported", 0, "RE2 no admite anticipación")
    return ("ok", text)


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_catalog([CORE])


def check(
    catalog: Catalog,
    text: str,
    transforms: Mapping[str, TransformInfo] = T,
) -> list[Problem]:
    return validate_machine(
        load_machine(text, source="core"), catalog, transforms, parse_expr=fake_parse
    )


def codes(problems: list[Problem]) -> list[str]:
    return [p.code for p in problems]


def test_una_machine_buena_no_tiene_problemas(catalog: Catalog) -> None:
    assert check(catalog, GOOD) == []


def test_transform_desconocido_en_pasos_ramas_y_triggers(catalog: Catalog) -> None:
    text = minimal(transform="core.no.existe") + (
        "  - parallel:\n      - run: core.dns.a\n      - run: core.tampoco.existe\n"
        "triggers:\n  - when: \"value == 'x'\"\n    run: core.ni.este\n"
    )
    found = check(catalog, text)
    assert codes(found) == ["unknown_transform"] * 3
    assert [p.path for p in found] == ["steps/0/run", "steps/1/parallel/1/run", "triggers/0/run"]
    assert [(p.line, p.col) for p in found] == [(5, 10), (8, 14), (11, 10)]
    assert "core.no.existe" in found[0].message


def test_transform_deshabilitado_no_bloquea(catalog: Catalog) -> None:
    disabled = {**T, "core.dns.a": TransformInfo(("rastro.DNSName",), enabled=False)}
    found = check(catalog, minimal(), disabled)
    assert codes(found) == ["disabled_transform"]
    assert blocking(found) == []


def test_tipo_de_entrada_desconocido(catalog: Catalog) -> None:
    found = check(catalog, minimal().replace("rastro.Domain", "rastro.Nada"))
    assert codes(found) == ["unknown_type"]
    assert (found[0].path, found[0].line, found[0].col) == ("input", 3, 8)


def test_tipo_desconocido_en_una_lista_de_entrada(catalog: Catalog) -> None:
    text = minimal().replace("rastro.Domain", "[rastro.Domain, rastro.Nada]")
    assert [p.path for p in check(catalog, text)] == ["input/1"]


def test_tipo_desconocido_en_filter_y_select(catalog: Catalog) -> None:
    text = minimal() + "  - filter: {type: rastro.Nada}\n  - select: {type: acme.Otro}\n"
    found = check(catalog, text)
    assert codes(found) == ["unknown_type", "unknown_type"]
    assert [p.path for p in found] == ["steps/1/filter/type", "steps/2/select/type"]


def test_el_primer_run_debe_aplicar_a_la_entrada(catalog: Catalog) -> None:
    found = check(catalog, minimal(transform="core.ip.only_v4"))
    assert codes(found) == ["not_applicable"]
    assert found[0].path == "steps/0/run"
    assert "rastro.Domain" in found[0].message


def test_aplicabilidad_con_herencia(catalog: Catalog) -> None:
    # core.dns.a toma rastro.DNSName; rastro.Domain hereda de él.
    assert check(catalog, minimal()) == []
    text = minimal(transform="core.vt.hash").replace("rastro.Domain", "rastro.SHA256Hash")
    assert check(catalog, text) == []
    # Al revés no: un transform de rastro.Domain no se aplica a un rastro.DNSName cualquiera.
    text = minimal(transform="core.crtsh.domain_to_subdomains").replace(
        "rastro.Domain", "rastro.DNSName"
    )
    assert codes(check(catalog, text)) == ["not_applicable"]


def test_aplicabilidad_con_varias_entradas_y_parallel(catalog: Catalog) -> None:
    head = "id: core.x\ndisplay_name: X\ninput: [rastro.IPv4Address, rastro.Domain]\nsteps:\n"
    ok = head + "  - parallel:\n      - run: core.ip.only_v4\n      - run: core.dns.a\n"
    assert check(catalog, ok) == []
    bad = head + "  - parallel:\n      - run: core.ip.only_v4\n"
    found = check(catalog, bad)
    assert codes(found) == ["not_applicable"] and found[0].path == "steps/0/parallel"


def test_aplicabilidad_tras_un_filtro_de_tipo(catalog: Catalog) -> None:
    head = "id: core.x\ndisplay_name: X\ninput: [rastro.IPv4Address, rastro.Domain]\nsteps:\n"
    text = head + "  - filter: {type: rastro.IPv4Address}\n  - run: core.ip.only_v4\n"
    assert check(catalog, text) == []


def test_solo_se_comprueba_el_primer_run(catalog: Catalog) -> None:
    text = minimal() + "  - run: core.ip.only_v4\n"
    assert check(catalog, text) == []


def test_ajustes(catalog: Catalog) -> None:
    text = minimal(transform="core.vt.hash").replace("rastro.Domain", "rastro.Hash") + (
        "    settings: {url: 'http://x', nope: 1, deep: 1, n: true, ratio: 2}\n"
    )
    found = check(catalog, text)
    assert sorted(codes(found)) == [
        "admin_only_setting", "setting_type", "setting_type", "unknown_setting",
    ]  # fmt: skip
    assert {p.path for p in found} == {
        "steps/0/settings/url", "steps/0/settings/nope", "steps/0/settings/deep",
        "steps/0/settings/n",
    }  # fmt: skip


def test_ajustes_en_una_rama(catalog: Catalog) -> None:
    text = minimal() + "  - parallel:\n      - run: core.dns.a\n        settings: {bar: 1}\n"
    assert [p.path for p in check(catalog, text)] == ["steps/1/parallel/0/settings/bar"]


def test_demasiados_pasos_contando_ramas(catalog: Catalog) -> None:
    head = minimal()  # 1 paso
    branches = "  - parallel:\n" + "      - run: core.dns.a\n" * 8  # 8 más
    ok = head + branches * 5 + "  - wait: 1\n" * 9  # 1 + 40 + 9 = 50
    assert check(catalog, ok) == []
    found = check(catalog, ok + "  - wait: 1\n")
    assert codes(found) == ["too_many_steps"]
    assert (found[0].path, found[0].line) == ("steps", 5)
    assert "51" in found[0].message


def test_espera_total(catalog: Catalog) -> None:
    ok = minimal() + "  - wait: 300\n" * 6
    assert check(catalog, ok) == []
    found = check(catalog, ok + "  - wait: 1\n")
    assert codes(found) == ["wait_total"]


def test_expresiones_con_su_columna(catalog: Catalog) -> None:
    text = minimal() + "  - filter: {where: \"value ? 1\"}\n  - select: {where: 'a ? b'}\n"
    found = check(catalog, text)
    assert codes(found) == ["expr_syntax", "expr_syntax"]
    # «  - filter: {where: » ocupa 20 columnas: la comilla es la 21, el texto empieza en la 22 y
    # «?» es su carácter 6 (desde 0).
    assert (found[0].path, found[0].line, found[0].col) == ("steps/1/filter/where", 6, 28)
    assert (found[1].line, found[1].col) == (7, 24)
    assert found[0].message == "símbolo inesperado «?»"


def test_expresion_en_bloque_cae_en_el_inicio_del_valor(catalog: Catalog) -> None:
    text = minimal() + "  - filter:\n      where: >-\n        value\n        ? 1\n"
    found = check(catalog, text)
    assert (found[0].line, found[0].col) == (7, 14)


def test_codigo_de_la_expresion_se_conserva(catalog: Catalog) -> None:
    text = minimal() + "  - filter: {where: \"value matches 'lookahead'\"}\n"
    assert codes(check(catalog, text)) == ["regex_unsupported"]


def test_triggers(catalog: Catalog) -> None:
    ok = (
        minimal() + "triggers:\n  - when: \"entity.type == 'rastro.Domain'\"\n    run: core.dns.a\n"
    )
    assert check(catalog, ok) == []
    bad_type = ok.replace("rastro.Domain'", "rastro.Nada'")
    assert codes(check(catalog, bad_type)) == ["unknown_type"]
    not_app = ok.replace("    run: core.dns.a\n", "    run: core.ip.only_v4\n")
    found = check(catalog, not_app)
    assert codes(found) == ["not_applicable"] and found[0].path == "triggers/0/run"
    expr = ok.replace("entity.type ==", "entity.type ? ")
    assert codes(check(catalog, expr)) == ["expr_syntax"]


def test_trigger_sobre_otro_tipo_que_la_entrada_vale(catalog: Catalog) -> None:
    text = minimal() + (
        "triggers:\n  - when: \"entity.type == 'rastro.SHA256Hash'\"\n    run: core.vt.hash\n"
    )
    assert check(catalog, text) == []


@pytest.mark.parametrize(
    ("cron", "code"),
    [("* 7 * * *", "cron_minute"), ("0 7 * *", "cron_fields"), ("0 25 * * *", "cron_range"),
     ("0 0 30 2 *", "cron_never")],
)  # fmt: skip
def test_cron(catalog: Catalog, cron: str, code: str) -> None:
    found = check(catalog, minimal() + f"schedule: '{cron}'\n")
    assert codes(found) == [code]
    assert (found[0].path, found[0].line, found[0].col) == ("schedule", 6, 11)


def test_sin_schedule_vale(catalog: Catalog) -> None:
    assert check(catalog, minimal() + "schedule: null\n") == []


def test_problemas_ordenados_por_linea(catalog: Catalog) -> None:
    text = minimal(transform="core.no.existe") + "schedule: 'x'\n"
    text = text.replace("rastro.Domain", "rastro.Nada")
    assert [p.line for p in check(catalog, text)] == [3, 5, 6]


def test_parser_por_defecto_es_el_de_e1(catalog: Catalog, monkeypatch: pytest.MonkeyPatch) -> None:
    from rastro_sdk.machines import validate

    seen: list[str] = []
    monkeypatch.setattr(validate, "_default_parser", lambda: lambda t: seen.append(t))
    defn: MachineDef = load_machine(minimal() + "  - filter: {where: 'a'}\n", source="core")
    assert validate_machine(defn, catalog, T) == []
    assert seen == ["a"]


def test_un_fallo_del_parser_que_no_es_de_expresion_no_se_oculta(catalog: Catalog) -> None:
    def broken(text: str) -> object:
        raise RuntimeError("fallo interno")

    defn = load_machine(minimal() + "  - filter: {where: 'a'}\n", source="core")
    with pytest.raises(RuntimeError):
        validate_machine(defn, catalog, T, parse_expr=broken)


def test_sin_expresiones_no_hace_falta_el_parser(
    catalog: Catalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rastro_sdk.machines import validate

    def missing() -> object:
        raise ImportError("sin E1")

    monkeypatch.setattr(validate, "_default_parser", missing)
    assert validate_machine(load_machine(minimal(), source="core"), catalog, T) == []
